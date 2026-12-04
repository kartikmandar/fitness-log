from contextlib import redirect_stderr, redirect_stdout
from hashlib import md5, sha1, sha256
from io import StringIO
import json
import lzma
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import recover_debian_sources as tool


PACKAGE = 'fixture'
VERSION = '1:2.3-4~deb12u1'
FINGERPRINT = 'A' * 40
DESCRIPTOR = 'fixture_2.3-4~deb12u1.dsc'
PART = 'fixture_2.3.orig.tar.xz'
SOURCE = b'fixture source archive bytes'
KEYRING = b'synthetic Debian archive keyring'


def signed_file(contents):
    return (b'-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n' + contents
            + b'-----BEGIN PGP SIGNATURE-----\n\nSynthetic signature verified by the fixture.\n'
              b'-----END PGP SIGNATURE-----\n')


def checksum_row(algorithm, name, contents):
    return f' {algorithm(contents).hexdigest()} {len(contents)} {name}\n'


class VerifyDebianArchiveSourcesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.packet = self.root / 'packet'
        self.keyring = self.root / 'debian-archive-keyring.gpg'
        self.keyring.write_bytes(KEYRING)
        self.inventory = self.root / 'debian-packages.arm64.json'
        self.inventory.write_text(json.dumps({
            'version': 1,
            'platform': 'linux/arm64',
            'revision': '2' * 40,
            'image_config_digest': 'sha256:' + '3' * 64,
            'dpkg_status_sha256': '4' * 64,
            'binary_packages': [{'source': PACKAGE, 'source_version': VERSION}],
            'source_packages': [{'package': PACKAGE, 'version': VERSION}],
        }))
        self.checksums = self.root / 'SHA256SUMS'
        self.checksums.write_text(f'{sha256(self.inventory.read_bytes()).hexdigest()}  {self.inventory.name}\n')
        self.package_dir = tool.package_directory(self.packet, PACKAGE, VERSION)
        self.package_dir.mkdir(parents=True)
        self.part = self.package_dir / PART
        self.part.write_bytes(SOURCE)
        self.dsc = self.package_dir / DESCRIPTOR
        descriptor_text = f'Source: {PACKAGE}\nVersion: {VERSION}\n' + ''.join(
            f'{field}:\n' + checksum_row(algorithm, PART, SOURCE)
            for field, algorithm in (('Checksums-Sha1', sha1), ('Checksums-Sha256', sha256), ('Files', md5))
        )
        self.dsc_payload = descriptor_text.encode()
        self.dsc.write_bytes(signed_file(self.dsc_payload))
        self.signed_payloads = {}
        self.archive = self.make_archive('bookworm')

    def make_archive(self, codename, *, pool='pool/main/f/fixture', expected_name=PART, source=SOURCE):
        text = f'Package: {PACKAGE}\nVersion: {VERSION}\nDirectory: {pool}\nChecksums-Sha256:\n'
        text += checksum_row(sha256, DESCRIPTOR, self.dsc.read_bytes())
        text += checksum_row(sha256, expected_name, source)
        source_index = self.root / f'{codename}-Sources.xz'
        source_index.write_bytes(lzma.compress((text + '\n').encode()))
        signed_index = self.root / f'{codename}-InRelease'
        release = (f'Origin: Debian\nCodename: {codename}\nDate: Tue, 01 Dec 2026 12:00:00 UTC\nSHA256:\n'
                   + checksum_row(sha256, 'main/source/Sources.xz', source_index.read_bytes())).encode()
        signed_release = signed_file(release)
        signed_index.write_bytes(signed_release)
        self.signed_payloads[signed_release] = release
        return codename, signed_index, source_index

    def gpgv(self, arguments, **options):
        self.assertEqual(arguments[0], 'gpgv')
        self.assertEqual(arguments[-1], '-')
        archive_keyring = Path(arguments[arguments.index('--keyring') + 1])
        self.assertNotEqual(archive_keyring, self.keyring)
        self.assertEqual(archive_keyring.parent, Path(arguments[arguments.index('--homedir') + 1]))
        self.assertEqual(archive_keyring.read_bytes(), KEYRING)
        plaintext = self.signed_payloads.get(options['input'])
        if plaintext is None:
            return subprocess.CompletedProcess(arguments, 1, b'', b'[GNUPG:] BADSIG fixture\n')
        status = f'[GNUPG:] VALIDSIG {FINGERPRINT} 2026-12-01\n'.encode()
        return subprocess.CompletedProcess(arguments, 0, plaintext, status)

    def verify(self, *archives):
        args = ['verify-archive', '--inventory', str(self.inventory), '--release-checksums', str(self.checksums),
                '--keyring', str(self.keyring)]
        for archive in archives or (self.archive,):
            args.extend(('--archive', *map(str, archive)))
        args.extend(('--json', str(self.packet)))
        self.stdout = StringIO()
        self.stderr = StringIO()
        with (patch.object(tool.subprocess, 'run', side_effect=self.gpgv),
              patch.object(tool, 'urlopen', side_effect=AssertionError('unexpected network access')),
              redirect_stdout(self.stdout), redirect_stderr(self.stderr)):
            return tool.main(args)

    def assert_rejected(self, *archives, reason):
        with self.assertRaises(SystemExit) as failure:
            self.verify(*archives)
        self.assertEqual(failure.exception.code, 1)
        self.assertIn(reason, self.stderr.getvalue())
        self.assertEqual(self.stdout.getvalue(), '')

    def test_signed_archive_verifies_locally_and_accepts_identical_overlap(self):
        overlap = self.make_archive('bookworm-updates')
        self.assertEqual(self.verify(self.archive, overlap), 0)
        report = json.loads(self.stdout.getvalue())
        self.assertEqual(report['release_checksums_sha256'], sha256(self.checksums.read_bytes()).hexdigest())
        self.assertEqual(report['archive_keyring_sha256'], sha256(KEYRING).hexdigest())
        self.assertEqual(report['plan']['sources'], [{'package': PACKAGE, 'version': VERSION}])
        entry, = report['sources']
        self.assertEqual(entry['files'][PART]['sha256'], sha256(SOURCE).hexdigest())
        self.assertEqual([archive['codename'] for archive in entry['archives']], ['bookworm', 'bookworm-updates'])
        self.assertEqual([archive['inrelease_sha256'] for archive in report['archives']],
                         [sha256(archive[1].read_bytes()).hexdigest() for archive in (self.archive, overlap)])
        self.assertTrue(all(archive['signers'] == [FINGERPRINT] for archive in report['archives']))

    def test_rejects_tampered_inventory_archive_signature_index_and_source_part(self):
        cases = ((self.inventory, 'release checksum'), (self.archive[1], 'signature verification failed'),
                 (self.archive[2], 'SHA-256 mismatch'), (self.dsc, 'SHA-256 mismatch'), (self.part, 'SHA-256 mismatch'))
        for path, reason in cases:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b'\n' if path == self.inventory else original[::-1])
                    self.assert_rejected(reason=reason)
                finally:
                    path.write_bytes(original)

    def test_rejects_differing_signed_copies_of_one_source_version(self):
        overlap = self.make_archive('bookworm-updates', source=b'other source archive bytes')
        self.assert_rejected(self.archive, overlap, reason='Signed archive indexes disagree')

    def test_rejects_archive_source_paths_with_traversal(self):
        for fields, reason in (({'pool': 'pool/main/../../fixture'}, 'Invalid signed pool path'),
                               ({'expected_name': '../' + PART}, 'Invalid or repeated SHA-256 record')):
            with self.subTest(fields=fields):
                self.assert_rejected(self.make_archive('bookworm-updates', **fields), reason=reason)

    def test_rejects_archive_index_and_descriptor_disagreement(self):
        claimed = sha256(SOURCE[::-1]).hexdigest().encode()
        descriptor = self.dsc_payload.replace(sha256(SOURCE).hexdigest().encode(), claimed)
        self.dsc.write_bytes(signed_file(descriptor))
        archive = self.make_archive('bookworm-updates')
        self.assert_rejected(archive, reason='Archive source index and descriptor disagree')

    def test_rejects_symlinked_package_directory(self):
        external = self.root / 'external-package'
        self.package_dir.rename(external)
        self.package_dir.symlink_to(external, target_is_directory=True)
        self.assert_rejected(reason='Missing or invalid directory')
