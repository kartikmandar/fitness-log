"""Exercise the MCP token reader against real ACLs on a disposable Windows volume."""

import csv
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

if os.name == "nt":
    from fitness_log_mcp.transport import ConfigurationError, read_token


TOKEN = "fl_" + "Z" * 43


@unittest.skipUnless(os.name == "nt", "requires the Windows file ACL APIs")
class WindowsTokenFileTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(prefix="fitness-log-token-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        identity = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"], text=True)
        self.user = next(row[-1] for row in csv.reader(identity.splitlines()) if row and row[-1].startswith("S-"))

    def acl(self, path, *changes):
        result = subprocess.run(["icacls.exe", str(path), *changes], capture_output=True)
        self.assertEqual(result.returncode, 0, "Could not set the ACL of a synthetic token fixture.")

    def private_file(self, path, *, system_and_admins=False):
        path.write_bytes(TOKEN.encode("ascii") + b"\r\n")
        grants = [f"*{self.user}:(F)"]
        if system_and_admins:
            grants.extend(["*S-1-5-18:(F)", "*S-1-5-32-544:(F)"])
        self.acl(path, "/grant:r", *grants)
        self.acl(path, "/inheritance:r")
        self.acl(path, "/setowner", f"*{self.user}")
        return path

    def test_owner_only_and_system_administrator_grants(self):
        for system_and_admins in (False, True):
            with self.subTest(system_and_admins=system_and_admins):
                path = self.private_file(self.root / f"test token {system_and_admins}", system_and_admins=system_and_admins)
                self.assertEqual(read_token(path), TOKEN)

    def test_unrelated_explicit_grant_is_rejected(self):
        path = self.private_file(self.root / "test token")
        self.acl(path, "/grant", "*S-1-5-32-545:(R)")
        with self.assertRaisesRegex(ConfigurationError, "owned by the current user"):
            read_token(path)

    def test_inherited_everyone_grant_is_rejected(self):
        directory = self.root / "shared"
        directory.mkdir()
        self.acl(directory, "/grant", f"*{self.user}:(OI)(CI)(F)", "*S-1-1-0:(OI)(CI)(R)")
        path = directory / "test token"
        path.write_text(TOKEN, encoding="ascii")
        self.acl(path, "/setowner", f"*{self.user}")
        with self.assertRaisesRegex(ConfigurationError, "owned by the current user"):
            read_token(path)

    def test_null_dacl_is_rejected(self):
        import ctypes
        from ctypes import wintypes

        path = self.private_file(self.root / "test token")
        # A null DACL makes the synthetic file accessible to everyone.
        set_security = ctypes.WinDLL("advapi32", use_last_error=True).SetNamedSecurityInfoW
        set_security.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD] + [ctypes.c_void_p] * 4
        set_security.restype = wintypes.DWORD
        result = set_security(str(path), 1, 0x80000004, None, None, None, None)
        self.assertEqual(result, 0, "Could not set a null DACL on the synthetic fixture.")
        with self.assertRaisesRegex(ConfigurationError, "owned by the current user"):
            read_token(path)

    def test_non_owned_file_is_rejected_even_with_an_allowed_dacl(self):
        path = self.private_file(self.root / "test token", system_and_admins=True)
        alternative = "*S-1-5-32-544" if self.user == "S-1-5-18" else "*S-1-5-18"
        result = subprocess.run(["icacls.exe", str(path), "/setowner", alternative], capture_output=True)
        if result.returncode:
            self.skipTest("the current account cannot assign another owner to the synthetic file")
        with self.assertRaisesRegex(ConfigurationError, "owned by the current user"):
            read_token(path)

    def test_symlink_to_private_file_is_rejected(self):
        path = self.private_file(self.root / "test token")
        link = self.root / "test link"
        try:
            link.symlink_to(path)
        except OSError as error:
            if getattr(error, "winerror", None) != 1314:
                raise
            self.skipTest("the current account cannot create a synthetic file symlink")
        with self.assertRaisesRegex(ConfigurationError, "owned by the current user"):
            read_token(link)


if __name__ == "__main__":
    unittest.main()
