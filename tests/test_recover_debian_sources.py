import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import recover_debian_sources as tool


PACKAGE = 'fixture'
VERSION = '1:2.3-4~deb12u1'
FINGERPRINT = 'A' * 40
DSC = 'fixture_2.3-4~deb12u1.dsc'
SOURCE = 'fixture_2.3.orig.tar.xz'
BLOBS = {DSC: b'signed descriptor fixture', SOURCE: b'source bytes'}


def digest(algorithm, contents):
    return hashlib.new(algorithm, contents).hexdigest()


def descriptor_payload(filename=SOURCE, version=VERSION):
    source = BLOBS[SOURCE]
    return (f'Source: {PACKAGE}\nVersion: {version}\n'
            + ''.join(f'{field}:\n {digest(algorithm, source)} {len(source)} {filename}\n'
                      for field, algorithm in (('Checksums-Sha1', 'sha1'), ('Checksums-Sha256', 'sha256'), ('Files', 'md5')))
            + '\n').encode()


def signature_result(payload=None, returncode=0):
    return subprocess.CompletedProcess(['gpgv'], returncode, payload or descriptor_payload(),
                                       f'[GNUPG:] VALIDSIG {FINGERPRINT} 2026-01-01\n'.encode())


class RecoverDebianSourcesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.packet = self.root / 'packet'
        self.inventory = self.make_inventory('arm64', '1')
        self.keyring = self.root / 'trusted.gpg'
        self.homedir = self.root / 'keyring-home'
        self.plan = tool.make_plan([self.inventory], None)

    def make_inventory(self, architecture, digest_char):
        path = self.root / f'inventory.{architecture}.json'
        path.write_text(json.dumps({
            'version': 1,
            'platform': f'linux/{architecture}',
            'revision': '2' * 40,
            'image_config_digest': 'sha256:' + digest_char * 64,
            'dpkg_status_sha256': '3' * 64,
            'binary_packages': [{'source': PACKAGE, 'source_version': VERSION}],
            'source_packages': [{'package': PACKAGE, 'version': VERSION}],
        }))
        return path

    def snapshot_json(self, endpoint):
        if endpoint == '/mr/package/fixture/1%3A2.3-4~deb12u1/srcfiles':
            return {'package': PACKAGE, 'version': VERSION,
                    'result': [{'hash': digest('sha1', data)} for data in BLOBS.values()]}
        for name, contents in BLOBS.items():
            address = digest('sha1', contents)
            if endpoint == f'/mr/file/{address}/info':
                return {'hash': address, 'result': [{'archive_name': 'debian-security', 'first_seen': '20260101T000000Z',
                                                    'name': name, 'path': '/pool/updates/main/f/fixture',
                                                    'size': len(contents)}]}
        self.fail(f'Unexpected Snapshot endpoint: {endpoint}')

    def snapshot_file(self, url, *, timeout):
        for contents in BLOBS.values():
            if url == f'{tool.SNAPSHOT}/file/{digest("sha1", contents)}':
                return BytesIO(contents)
        self.fail(f'Unexpected source request: {url}')

    def recover_fixture(self):
        with (patch.object(tool, 'snapshot_json', side_effect=self.snapshot_json),
              patch.object(tool, 'urlopen', side_effect=self.snapshot_file)):
            tool.recover(self.packet, self.plan, self.keyring, self.homedir)
        return tool.package_directory(self.packet, PACKAGE, VERSION)

    def test_plan_deduplicates_both_architectures_and_checks_exact_source_version(self):
        other = self.make_inventory('amd64', '4')
        plan = tool.make_plan([self.inventory, other], [f'{PACKAGE}={VERSION}'])
        self.assertEqual(len(plan['images']), 2)
        self.assertEqual(plan['sources'], self.plan['sources'])
        self.assertEqual(plan, tool.make_plan([other, self.inventory], None))
        with self.assertRaisesRegex(ValueError, 'exact package=version'):
            tool.make_plan([self.inventory], ['fixture=2.3-4~deb12u1'])
        modified = json.loads(other.read_bytes())
        modified['source_packages'][0]['version'] = '2.0'
        other.write_text(json.dumps(modified))
        with self.assertRaisesRegex(ValueError, 'does not match installed packages'):
            tool.make_plan([other], None)

    @patch.object(tool.subprocess, 'run', return_value=signature_result())
    def test_recover_and_verify_offline_then_reject_changed_part_and_missing_file(self, gpgv):
        directory = self.recover_fixture()
        self.assertEqual(directory.name, '1%3A2.3-4~deb12u1')
        self.assertEqual({path.name for path in directory.iterdir()}, {DSC, SOURCE})
        args = gpgv.call_args.args[0]
        self.assertEqual(args[:5], ['gpgv', '--homedir', str(self.homedir), '--keyring', str(self.keyring)])
        with patch.object(tool, 'urlopen', side_effect=AssertionError('unexpected network access')):
            tool.verify_packet(self.packet, self.plan, self.keyring, self.homedir)
            (directory / SOURCE).write_bytes(BLOBS[SOURCE][::-1])
            with self.assertRaisesRegex(ValueError, 'SHA1 mismatch'):
                tool.verify_packet(self.packet, self.plan, self.keyring, self.homedir)
            (directory / SOURCE).unlink()
            with self.assertRaisesRegex(ValueError, 'Incomplete or unexpected files'):
                tool.verify_packet(self.packet, self.plan, self.keyring, self.homedir)

    @patch.object(tool.subprocess, 'run', return_value=signature_result())
    def test_rejects_modified_inventory_or_extra_package_directory(self, _gpgv):
        self.recover_fixture()
        with self.inventory.open('a') as file:
            file.write('\n')
        with self.assertRaisesRegex(ValueError, 'does not match the selected image inventories'):
            tool.verify_packet(self.packet, tool.make_plan([self.inventory], None), self.keyring, self.homedir)
        (self.packet / 'sources' / 'pkg-extra').mkdir()
        with self.assertRaisesRegex(ValueError, 'Unexpected packet source directories'):
            tool.verify_packet(self.packet, self.plan, self.keyring, self.homedir)

    @patch.object(tool.subprocess, 'run')
    def test_invalid_signature_identity_and_part_name_leave_no_packet(self, gpgv):
        for response, error in (
            (signature_result(returncode=1), 'signature verification failed'),
            (signature_result(payload=descriptor_payload(version='2.3-4')), 'another package or version'),
            (signature_result(payload=descriptor_payload(filename='../source')), 'Invalid or repeated source part'),
        ):
            with self.subTest(error=error):
                gpgv.return_value = response
                with self.assertRaisesRegex(ValueError, error):
                    self.recover_fixture()
                self.assertFalse(self.packet.exists())
