"""Publication checks use disposable repositories and synthetic identifiers."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class PrivacyHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME="Test Contributor", GIT_COMMITTER_NAME="Test Contributor",
                        GIT_AUTHOR_EMAIL="dev@example.org", GIT_COMMITTER_EMAIL="dev@example.org")
        self.git("init", "-q")
        shutil.copytree(SCRIPTS, self.repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True,
                              capture_output=True)

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-qm", subject)

    def scan(self):
        return subprocess.run([sys.executable, str(self.repo / "scripts" / "privacy-check.py"), "--history"],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_effective_commit_identity_is_checked_without_echoing_it(self):
        command = [sys.executable, str(self.repo / "scripts/privacy-check.py"), "--identity"]
        self.assertEqual(subprocess.run(command, env=self.env).returncode, 0)
        address = "fixture" + "@" + "mail.demo-company.dev"
        for key in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
            result = subprocess.run(command, env=self.env | {key: address}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn(address, result.stderr + result.stdout)

    def test_clean_history_passes(self):
        self.commit("Add reusable scripts")
        result = self.scan()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_history_catches_removed_private_file_and_redacts_identity(self):
        secret_path = self.repo / "private" / "person.txt"
        secret_path.parent.mkdir()
        secret_path.write_text("synthetic")
        private_email = "local-identity" + "@" + "workstation.local"
        self.env["GIT_COMMITTER_EMAIL"] = private_email
        self.commit("First revision")
        secret_path.unlink()
        self.env["GIT_COMMITTER_EMAIL"] = "dev@example.org"
        self.commit("Remove private fixture")
        result = self.scan()
        self.assertEqual(result.returncode, 1)
        self.assertIn("file object", result.stderr)
        self.assertIn("committer email", result.stderr)
        self.assertNotIn(private_email, result.stderr + result.stdout)
        self.assertNotIn(secret_path.name, result.stderr + result.stdout)
