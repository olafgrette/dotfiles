"""Exercise the Fish importer with local rsync and a temporary mount table."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


FUNCTION = Path(__file__).resolve().parents[1] / ".config/fish/functions/insta_360_pull.fish"
FILES = {
    "VID_20261128_123456_00_123.insv": b"recording",
    "LRV_20261128_123456_01_123.lrv": b"proxy",
}
STAMP = "2026-11-28T12-34"


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux mount identity")
class Insta360PullTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.drive = self.home / "gdrive"
        self.drive.mkdir()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.camera = self.home / "camera card/DCIM/Camera01"
        self.camera.mkdir(parents=True)
        for name, content in FILES.items():
            (self.camera / name).write_bytes(content)

    def pull(self, *args, home=None):
        return subprocess.run(
            ["fish", "--no-config", "-c", 'source "$argv[1]"; insta_360_pull $argv[2..]',
             str(FUNCTION), "--source", "camera card", *args],
            cwd=self.home, env={"HOME": str(home or self.home), "PATH": f"{self.bin}:{os.environ['PATH']}"},
            text=True, capture_output=True, timeout=10,
        )

    def mount_table(self, *, source="gdrive:", fstype="fuse.rclone", target=None, id_offset=0,
                    after_file_check=""):
        # Both the fixture and the open directory have the temporary filesystem's mount ID.
        mount_id = int(subprocess.check_output(
            ["findmnt", "--raw", "--noheadings", "--output", "ID", "--target", self.drive],
            text=True,
        )) + id_offset
        table = self.home / "mountinfo"
        table.write_text(f"{mount_id} 1 0:42 / {target or self.drive} rw - {fstype} {source} rw\n")
        stub = self.bin / "findmnt"
        findmnt = shutil.which("findmnt")
        body = f'#!/bin/sh\nset -eu\n"{findmnt}" --kernel --tab-file "$HOME/mountinfo" "$@"\n'
        if after_file_check:
            # The first successful check precedes the scan. Detach after the next check,
            # while the first transfer holds the directory open.
            body += ('if [ ! -e "$HOME/preflight-done" ]; then\n'
                     '    touch "$HOME/preflight-done"\n'
                     '    exit 0\n'
                     'fi\n' + after_file_check)
        stub.write_text(body)
        stub.chmod(0o755)

    def assert_import(self, destination):
        self.assertEqual({p.name: p.read_bytes() for p in (destination / STAMP).iterdir()}, FILES)

    def test_default_copies_pair_to_verified_drive(self):
        self.mount_table()
        result = self.pull()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_import(self.drive / "insta360_raws")

    def test_real_unmounted_directory_rejected(self):
        for args in ((), ("--dry-run",), ("--destination", str(self.drive / "insta360_raws"))):
            with self.subTest(args=args):
                result = self.pull(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Expected rclone mount gdrive:", result.stderr)
                self.assertNotIn("Scanning camera", result.stdout)
                self.assertNotIn("Ready:", result.stdout)
                self.assertEqual(list(self.drive.iterdir()), [])

    def test_aliases_of_default_require_verified_mount(self):
        backing = self.home / "drive-backing"
        self.drive.rename(backing)
        self.drive.symlink_to(backing)
        home_alias = self.home / "home-alias"
        home_alias.symlink_to(self.home)
        for args in ((), ("--destination", "gdrive/insta360_raws"),
                     ("--destination", f"{home_alias}/gdrive/insta360_raws/"),
                     ("--destination", str(backing / "insta360_raws"))):
            with self.subTest(args=args):
                result = self.pull(*args, home=home_alias)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Expected rclone mount gdrive:", result.stderr)
                self.assertEqual(list(backing.iterdir()), [])

    def test_wrong_mount_rejected(self):
        for change in (dict(source="other:"), dict(fstype="ext4"), dict(target=self.home),
                       dict(id_offset=1)):
            with self.subTest(change=change):
                self.mount_table(**change)
                result = self.pull()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Expected rclone mount gdrive:", result.stderr)
                self.assertNotIn("Scanning camera", result.stdout)
                self.assertEqual(list(self.drive.iterdir()), [])

    def test_empty_mount_id_stops_before_scan(self):
        self.mount_table()
        awk = self.bin / "awk"
        awk.write_text("#!/bin/sh\nexit 0\n")
        awk.chmod(0o755)
        result = self.pull()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr, f"Cannot read mount ID for {self.drive}\n")
        self.assertNotIn("Scanning camera", result.stdout)
        self.assertEqual(list(self.drive.iterdir()), [])

    def test_detach_after_check_keeps_first_write_on_open_directory_and_stops_next(self):
        self.mount_table(after_file_check='mv "$HOME/gdrive" "$HOME/detached"\n'
                                          'mkdir "$HOME/gdrive"\n'
                                          ': > "$HOME/mountinfo"\n')
        result = self.pull()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Expected rclone mount gdrive:", result.stderr)
        self.assertEqual(list(self.drive.iterdir()), [])
        copied = list((self.home / "detached/insta360_raws" / STAMP).iterdir())
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0].read_bytes(), FILES[copied[0].name])

    def test_mount_directory_disappears_between_files(self):
        self.mount_table(after_file_check='mv "$HOME/gdrive" "$HOME/detached"\n')
        result = self.pull()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Cannot open Drive mount directory", result.stderr)
        self.assertNotIn("rsync exit", result.stderr)
        self.assertFalse(self.drive.exists())

    def test_verified_drive_reports_rsync_failure(self):
        self.mount_table()
        stub = self.bin / "rsync"
        stub.write_text("#!/bin/sh\nexit 23\n")
        stub.chmod(0o755)
        result = self.pull()
        self.assertEqual(result.returncode, 23)
        self.assertIn("rsync exit 23", result.stderr)

    def test_explicit_local_destination(self):
        self.drive.rmdir()
        result = self.pull("--destination", "local copies")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_import(self.home / "local copies")
        self.assertFalse(self.drive.exists())

    def test_missing_drive_and_help(self):
        self.drive.rmdir()
        result = self.pull()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Drive mount directory not found", result.stderr)
        help_result = self.pull("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("Usage: insta_360_pull", help_result.stdout)
        self.assertFalse(self.drive.exists())

    def test_missing_partner_stops_before_copy(self):
        self.mount_table()
        next(self.camera.glob("*.lrv")).unlink()
        result = self.pull()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing or empty recording partner", result.stderr)
        self.assertEqual(list(self.drive.iterdir()), [])

    def test_dry_run_on_verified_drive(self):
        self.mount_table()
        result = self.pull("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Preview complete", result.stdout)
        self.assertEqual(list(self.drive.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
