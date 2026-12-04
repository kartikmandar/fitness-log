import io
import json
from hashlib import sha256
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import verify_bridge_sources as verifier


NAME = 'fixture-package'
VERSION = '1.0'
DIST = 'fixture_package-1.0.dist-info'
MODULE = 'fixture_package/__init__.py'
WHEEL_TAG = b'Wheel-Version: 1.0\nTag: py3-none-any\n'


def tar_bytes(files, mode='w'):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def checksum(data):
    return sha256(data).hexdigest()


class BridgeSourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_sdist_checks_digest_and_metadata_identity(self):
        prefix = 'fixture_package-1.0'
        cargo = b'[[package]]\nname = "fixture-crate"\nversion = "1.2.3"\n'
        source = tar_bytes({f'{prefix}/PKG-INFO': b'Name: fixture_package\nVersion: 1.0\n',
                            f'{prefix}/Cargo.lock': cargo}, mode='w:gz')
        path = self.root / f'{prefix}.tar.gz'
        path.write_bytes(source)
        with verifier.verified_file(path, checksum(source), len(source)) as raw:
            evidence = verifier.metadata_from_sdist(raw, NAME, VERSION)
        self.assertEqual(evidence, {
            'member': f'{prefix}/Cargo.lock', 'sha256': checksum(cargo),
            'packages': {('fixture-crate', '1.2.3'): {'name': 'fixture-crate', 'version': '1.2.3'}},
        })
        with verifier.verified_file(path, checksum(source), len(source)) as raw:
            with self.assertRaisesRegex(ValueError, 'different distribution'):
                verifier.metadata_from_sdist(raw, NAME, '1.1')
        path.write_bytes(source[:-1] + bytes([source[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, 'recorded size and SHA-256'):
            with verifier.verified_file(path, checksum(source), len(source)):
                self.fail('Changed source bytes passed the digest check.')

    def test_locked_wheel_matches_installed_payload_and_excludes_record(self):
        wheel = self.root / 'fixture_package-1.0-py3-none-any.whl'
        module = b'VALUE = 1\n'
        with ZipFile(wheel, 'w') as archive:
            archive.writestr(MODULE, module)
            archive.writestr(f'{DIST}/WHEEL', WHEEL_TAG)
            archive.writestr(f'{DIST}/RECORD', b'original wheel records')
        reference = {'url': f'https://files.pythonhosted.org/packages/test/{wheel.name}',
                     'hash': 'sha256:' + checksum(wheel.read_bytes()), 'size': wheel.stat().st_size}
        lock = {NAME: {'wheels': [reference]}}
        inventory = {'python_packages': [{'name': NAME, 'version': VERSION},
                                         {'name': verifier.ADAPTER, 'version': VERSION}]}
        manifest = json.dumps([{'Layers': ['layer.tar']}]).encode()
        for contents in (module, b'VALUE = 2\n'):
            with self.subTest(contents=contents):
                layer = tar_bytes({
                    verifier.MCP_SITE + MODULE: contents,
                    verifier.MCP_SITE + f'{DIST}/WHEEL': WHEEL_TAG,
                    verifier.MCP_SITE + f'{DIST}/RECORD': b'installer regenerated different records',
                    verifier.MCP_SITE + 'fitness_log_mcp-1.0.dist-info/WHEEL': WHEEL_TAG,
                })
                image = tar_bytes({'manifest.json': manifest, 'layer.tar': layer})
                with tarfile.open(fileobj=io.BytesIO(image)) as archive:
                    if contents == module:
                        result = verifier.verify_image_wheels(archive, inventory, lock, self.root)
                        self.assertEqual(result, {NAME: {**verifier.artifact(reference), 'verified_payload_files': 2}})
                    else:
                        with self.assertRaisesRegex(ValueError, 'Wheel payload differs from the image'):
                            verifier.verify_image_wheels(archive, inventory, lock, self.root)

    def test_rust_sbom_is_bound_to_the_image_and_locked_crate(self):
        crate = b'fixture registry source'
        crate_dir = self.root / 'rust' / 'crates'
        crate_dir.mkdir(parents=True)
        archive = crate_dir / 'fixture-crate-1.2.3.crate'
        archive.write_bytes(crate)
        sbom_path = self.root / 'rust' / 'evidence' / 'wheels' / 'arm64' / NAME / 'fixture.cdx.json'
        sbom_path.parent.mkdir(parents=True)
        sbom = json.dumps({'components': [{'purl': 'pkg:cargo/fixture-crate@1.2.3?fixture=1'},
                                          {'purl': 'pkg:cargo/fixture-workspace@1.0'}]}).encode()
        sbom_path.write_bytes(sbom)
        inventories = [{'platform': 'linux/arm64', 'python_packages': [
            {'name': NAME, 'sboms': {sbom_path.name: checksum(sbom)}},
        ]}]
        cargo = {NAME: {'packages': {
            ('fixture-crate', '1.2.3'): {'source': verifier.CRATES_REGISTRY, 'checksum': checksum(crate)},
            ('fixture-workspace', '1.0'): {'name': 'fixture-workspace', 'version': '1.0'},
        }}}
        trusted_sboms = verifier.verified_sboms(self.root, inventories)
        self.assertEqual(verifier.verify_rust(self.root, trusted_sboms, cargo), [{
            'name': 'fixture-crate', 'version': '1.2.3', 'sha256': checksum(crate),
            'filename': archive.name, 'size': len(crate),
            'owners': [{'wheel': NAME, 'platform': 'linux/arm64', 'sbom': sbom_path.name,
                        'sbom_sha256': checksum(sbom)}],
        }])
        sbom_path.write_bytes(sbom.replace(b'1.2.3', b'1.2.4'))
        with self.assertRaisesRegex(ValueError, 'recorded size and SHA-256'):
            verifier.verified_sboms(self.root, inventories)
        sbom_path.write_bytes(sbom)
        archive.write_bytes(b'changed' + crate[7:])
        with self.assertRaisesRegex(ValueError, 'recorded size and SHA-256'):
            verifier.verify_rust(self.root, trusted_sboms, cargo)

    def test_openssl_wheel_evidence_checks_source_and_architecture(self):
        url = 'https://example.invalid/openssl-4.0.3.tar.gz'
        digest = checksum(b'pinned OpenSSL source archive')
        pins = {'cryptography': {'version': '4.0.3', 'artifacts': [{'url': url, 'sha256': digest}]}}
        platform = 'linux/arm64'
        flags = 'linux-aarch64 no-shared'
        sbom_digest = checksum(b'synthetic audited SBOM')

        def evidence(*, source_url=url, source_hash=digest, architecture='aarch64'):
            return {'wheel': 'cryptography', 'platform': platform, 'sbom': 'sbom.json',
                    'sbom_sha256': sbom_digest, 'content': {'components': [{
                        'name': 'openssl', 'version': '4.0.3',
                        'hashes': [{'alg': 'SHA-256', 'content': source_hash}],
                        'externalReferences': [{'type': 'distribution', 'url': source_url}],
                        'properties': [{'name': 'build:operating-system', 'value': 'linux'},
                                       {'name': 'build:architecture', 'value': architecture},
                                       {'name': 'build:flags', 'value': flags}],
                    }]}}

        self.assertEqual(verifier.openssl_wheel_evidence(pins, [evidence()], {platform}), [
            {'platform': platform, 'sbom_sha256': sbom_digest, 'build_flags': flags},
        ])
        for change in ({'source_url': url + '.changed'}, {'source_hash': checksum(b'other source')},
                       {'architecture': 'x86_64'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'OpenSSL source or build inputs'):
                verifier.openssl_wheel_evidence(pins, [evidence(**change)], {platform})
