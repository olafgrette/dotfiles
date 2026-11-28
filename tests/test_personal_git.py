"""Exercise author defaults through the installer and Git in an isolated HOME."""

from pathlib import Path
import shutil
import subprocess
import unittest

from tests import test_install


class PersonalGitTest(unittest.TestCase):
    def setUp(self):
        fixture = test_install.InstallTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.home = fixture.home
        self.allowlist = fixture.repo / "personal-hosts"
        self.allowlist.write_text("unknown-test-host\n")
        for key in list(fixture.env):
            if key.startswith("GIT_"):
                del fixture.env[key]
        fixture.env["GIT_CONFIG_NOSYSTEM"] = "1"
        fixture.env["XDG_CONFIG_HOME"] = str(fixture.root / "xdg config")
        self.env = fixture.env
        self.xdg = Path(self.env["XDG_CONFIG_HOME"]) / "git/config"
        self.local = self.home / ".gitconfig.local"
        self.activation = self.home / ".local/state/dotfiles/git-personal.inc"
        self.shared = fixture.repo / ".config/git/personal.inc"
        self.binary = shutil.which("git")

    def install(self):
        self.fixture.install("--background")

    def install_fails(self, error):
        result = subprocess.run(["bash", str(self.fixture.repo / "install.sh"), "--background"],
                                env=self.env, text=True, capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(error, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def git(self, *args, status=0):
        result = subprocess.run([self.binary, "config", *args], cwd=self.home, env=self.env,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout.rstrip("\n")

    def test_defaults_local_override_and_ordinary_global_writes(self):
        shared = self.shared.read_bytes()
        self.install()
        inode = self.xdg.stat().st_ino
        self.install()
        self.assertEqual(self.xdg.stat().st_ino, inode)
        self.assertEqual(self.git("--get-all", "user.name"), "Olaf Grette")
        self.assertEqual(self.git("--get-all", "user.email"), "olaf@grette.org")
        self.local.write_text("[user]\n\temail = private@example.test\n")
        self.assertEqual(self.git("user.email"), "private@example.test")
        self.git("--global", "user.email", "global@example.test")
        self.install()
        self.assertEqual(self.git("user.email"), "global@example.test")
        self.assertEqual(self.shared.read_bytes(), shared)
        self.assertFalse(self.xdg.is_symlink())
        self.assertFalse((self.home / ".config/git/config").exists())

    def test_existing_xdg_and_home_configs_keep_their_order(self):
        self.xdg.parent.mkdir(parents=True)
        config = self.home / "private-config"
        config.write_bytes(b"\xef\xbb\xbf[UsEr]\r\n\tNaMe = XDG Author\r\n"
                           b"[include]\r\n\tpath = private.inc\r\n")
        config.chmod(0o640)
        self.xdg.symlink_to(config)
        private = self.xdg.with_name("private.inc")
        private.write_text("[user]\n\temail = xdg@example.test\n")
        legacy = self.home / ".gitconfig"
        legacy.write_text("[user]\n\temail = home@example.test\n")
        self.install()
        self.assertEqual(self.git("user.name"), "XDG Author")
        self.assertEqual(self.git("user.email"), "home@example.test")
        self.assertEqual(config.stat().st_mode & 0o777, 0o640)
        self.assertTrue(self.xdg.is_symlink())
        self.git("--global", "user.name", "Global Author")
        self.assertEqual(self.git("--file", str(legacy), "user.name"), "Global Author")
        legacy.unlink()
        self.assertEqual(self.git("user.email"), "xdg@example.test")
        self.assertEqual(self.git("user.name"), "XDG Author")
        self.git("--global", "user.name", "Updated XDG Author")
        self.assertEqual(self.git("user.name"), "Updated XDG Author")

    def test_unknown_host_and_allowlist_removal(self):
        self.allowlist.write_text("")
        self.local.write_text("[user]\n\temail = private@example.test\n")
        self.install()
        self.assertFalse(self.xdg.exists())
        self.git("user.name", status=1)
        self.git("user.email", status=1)
        self.allowlist.write_text("unknown-test-host\n")
        self.install()
        self.assertEqual(self.git("user.email"), "private@example.test")
        self.git("--global", "--add", "include.path", "user-owned.inc")
        self.allowlist.write_text("")
        self.install()
        self.install()
        self.git("user.name", status=1)
        self.git("user.email", status=1)
        self.assertEqual(self.git("--global", "--get-all", "include.path"), "user-owned.inc")
        self.assertTrue(self.local.exists())

    def test_existing_git_writer_retains_lock_and_data(self):
        self.xdg.parent.mkdir(parents=True)
        original = b"[user]\n\temail = current@example.test\n"
        self.xdg.write_bytes(original)
        lock = self.xdg.with_suffix(".lock")
        lock.write_text("another writer\n")
        self.install_fails("lock already exists")
        self.assertEqual(lock.read_text(), "another writer\n")
        self.assertEqual(self.xdg.read_bytes(), original)

    def test_checkout_cannot_be_the_writable_global_config(self):
        self.xdg.parent.mkdir(parents=True)
        self.xdg.symlink_to(self.shared)
        original = self.shared.read_bytes()
        self.install_fails("points into the dotfiles checkout")
        self.assertEqual(self.shared.read_bytes(), original)

    def test_delist_from_another_xdg_restores_default_global_write_target(self):
        first = self.env["XDG_CONFIG_HOME"]
        second = str(self.fixture.root / "second")
        self.install()
        self.local.write_text("[user]\n\temail = override@example.test\n")
        self.env["XDG_CONFIG_HOME"] = second
        self.install()
        self.assertEqual(self.git("user.email"), "override@example.test")
        self.env["XDG_CONFIG_HOME"] = str(self.fixture.root / "third")
        self.allowlist.write_text("")
        self.install()
        for directory in (first, second):
            with self.subTest(xdg=directory):
                self.env["XDG_CONFIG_HOME"] = directory
                self.assertFalse((Path(directory) / "git/config").exists())
                self.git("user.name", status=1)
                self.git("user.email", status=1)
        self.git("--global", "user.email", "work@example.test")
        self.assertEqual(self.git("--file", str(self.home / ".gitconfig"), "user.email"),
                         "work@example.test")

    def test_work_skips_an_unreadable_unmanaged_config(self):
        self.allowlist.write_text("")
        self.xdg.parent.mkdir(parents=True)
        self.xdg.write_text("[user]\n\temail = private@example.test\n")
        self.xdg.chmod(0)
        lock = self.xdg.with_suffix(".lock")
        lock.write_text("another writer")
        self.install()
        self.assertEqual(self.xdg.stat().st_mode & 0o777, 0)
        self.assertEqual(lock.read_text(), "another writer")
        self.assertFalse(self.activation.exists())

    def test_withdrawal_preserves_user_config_and_direct_user_include(self):
        self.xdg.parent.mkdir(parents=True)
        private = self.home / "private-config"
        original = (b'\xef\xbb\xbf# private configuration\r\n[include]\r\n\tpath = "'
                    + str(self.shared).encode() + b'"\r\n[user]\r\n\temail = work@example.test')
        private.write_bytes(original)
        self.xdg.symlink_to(private)
        self.install()
        self.allowlist.write_text("")
        self.install()
        self.assertEqual(private.read_bytes(), original)
        self.assertTrue(self.xdg.is_symlink())
        self.assertEqual(self.git("user.name"), "Olaf Grette")  # User's direct include.
        self.assertEqual(self.git("user.email"), "work@example.test")

    def test_existing_empty_config_survives_and_edited_tag_is_withdrawn(self):
        self.xdg.parent.mkdir(parents=True)
        self.xdg.touch()
        self.install()
        self.xdg.write_bytes(self.xdg.read_bytes().replace(b"\tpath = ", b"  path=").rstrip(b"\n"))
        self.install()
        self.assertEqual(self.git("--get-all", "user.name"), "Olaf Grette")
        self.xdg.write_bytes(self.xdg.read_bytes().replace(b"\tpath =", b"  path =").rstrip(b"\n"))
        self.allowlist.write_text("")
        self.install()
        self.assertEqual(self.xdg.read_bytes(), b"")

    def test_replaced_generated_config_is_user_owned(self):
        self.install()
        self.xdg.write_bytes(b"")
        self.install()
        self.allowlist.write_text("")
        self.install()
        self.assertEqual(self.xdg.read_bytes(), b"")

    def test_busy_withdrawal_disables_identity_before_retrying_cleanup(self):
        self.install()
        self.local.write_text("[user]\n\temail = private@example.test\n")
        lock = self.xdg.with_suffix(".lock")
        lock.touch()
        self.allowlist.write_text("")
        self.install_fails("lock already exists")
        self.git("user.name", status=1)
        self.git("user.email", status=1)
        lock.unlink()
        self.install()
        self.assertFalse(self.xdg.exists())
        self.assertFalse(self.activation.exists())

    def test_moved_checkout_and_conflicting_activation(self):
        self.activation.parent.mkdir(parents=True)
        self.activation.write_text("# user-owned\n")
        self.install_fails("Conflicting")
        self.assertEqual(self.activation.read_text(), "# user-owned\n")
        self.assertFalse(self.xdg.exists())
        self.activation.unlink()
        self.activation.symlink_to(self.local)
        self.install_fails("Conflicting")
        self.assertTrue(self.activation.is_symlink())
        self.activation.unlink()
        self.install()
        moved = self.fixture.root / "moved checkout"
        self.fixture.repo.rename(moved)
        self.fixture.repo = moved
        self.install()
        self.assertEqual(self.git("--get-all", "user.name"), "Olaf Grette")
        (moved / "personal-hosts").write_text("")
        self.install()
        self.git("user.name", status=1)
