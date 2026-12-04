import io
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from tools.verify_runtime_sources import package_payload, release_files, sha256, tar_file_hashes


def add_file(archive, name, content):
    member = tarfile.TarInfo(name)
    member.size = len(content)
    archive.addfile(member, io.BytesIO(content))


class RuntimeSourceTests(unittest.TestCase):
    def test_release_manifest_detects_changes_and_unsafe_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            content = b'public artifact'
            artifact = root / 'artifact.tar.gz'
            artifact.write_bytes(content)
            sums = root / 'SHA256SUMS'
            digest = sha256(content)
            sums.write_text(f'{digest}  {artifact.name}\n')
            self.assertEqual(release_files(root), {artifact.name: digest})
            artifact.write_bytes(b'changed artifact')
            with self.assertRaisesRegex(ValueError, 'changed release file'):
                release_files(root)
            sums.write_text(f'{digest}  ../artifact.tar.gz\n')
            with self.assertRaisesRegex(ValueError, 'Invalid release checksum record'):
                release_files(root)

    def test_source_inventory_rejects_duplicate_members(self):
        content = io.BytesIO()
        with tarfile.open(fileobj=content, mode='w') as archive:
            add_file(archive, 'demo/__init__.py', b'first')
            add_file(archive, 'demo/__init__.py', b'shadowed')
        content.seek(0)
        with tarfile.open(fileobj=content) as archive:
            with self.assertRaisesRegex(ValueError, 'duplicate source entry'):
                tar_file_hashes(archive, 'demo/')

    @patch.dict('tools.verify_runtime_sources.PACKAGES', {'demo': ('1', 'src/demo', 'py3-none-any')})
    def test_wheel_and_sdist_have_to_match_package_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with tarfile.open(root / 'demo-1.tar.gz', 'w:gz') as archive:
                add_file(archive, 'demo-1/src/demo/__init__.py', b'v1')
            wheel_name = 'demo-1-py3-none-any.whl'
            for wheel_payload in (b'v1', b'v2'):
                with zipfile.ZipFile(root / wheel_name, 'w') as wheel:
                    wheel.writestr('demo/__init__.py', wheel_payload)
                    wheel.writestr('demo-1.dist-info/METADATA', b'Name: demo')
                    wheel.writestr('demo-1.dist-info/RECORD', b'generated on installation')
                if wheel_payload == b'v1':
                    filename, installed, count = package_payload(root, 'demo')
                    self.assertEqual(filename, wheel_name)
                    self.assertEqual(count, 1)
                    self.assertEqual(set(installed), {'demo/__init__.py', 'demo-1.dist-info/METADATA'})
                else:
                    with self.assertRaisesRegex(ValueError, 'Wheel and source package differ'):
                        package_payload(root, 'demo')
