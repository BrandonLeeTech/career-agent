"""Offline privacy checks using generated markers only."""

from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


SCANNER = Path(__file__).resolve().parents[1] / "scripts" / "privacy-check.py"
CHECKS = runpy.run_path(str(SCANNER))
findings = CHECKS["findings_for_file"]
public_email = CHECKS["is_public_email"]


class FilePrivacyTests(unittest.TestCase):
    def test_contacts_credentials_and_platform_paths_are_flagged(self):
        examples = [
            "fixture" + "@" + "mail.demo-company.dev",
            "/" + "Users/" + "synthetic/work",
            "/" + "home/" + "synthetic/work",
            "C:" + "\\Users\\" + "synthetic\\work",
            "phone: " + "+1 202 555 0149",
            "https://www.linkedin.com/" + "in/" + "synthetic",
            "ghp_" + "a" * 32,
            "AIza" + "a" * 35,
            "sk-ant-" + "a" * 20,
            "github_pat_" + "a" * 64,
            "xoxb-" + "a" * 20,
        ]
        for value in examples:
            with self.subTest(category=examples.index(value)):
                self.assertTrue(findings(Path("README.md"), value.encode()))

    def test_fictional_email_and_portable_paths_are_allowed(self):
        for value in ("sample@example.org", "User@example.test", "user@users.noreply.github.com",
                      "noreply@github.com", "$HOME/project", "~/project", "python3.11"):
            self.assertEqual(findings(Path("README.md"), value.encode()), [])
        self.assertTrue(public_email("123+test[bot]@users.noreply.github.com"))
        for address in ("example.org", "fixture@localhost", "fixture" + "@" + "computer.local",
                        "fixture" + "@" + "example.org.company.dev"):
            self.assertFalse(public_email(address))

    def test_private_files_and_uninspectable_contents_are_flagged(self):
        for name, raw in ((".agents/settings.json", b"{}"), (".claude/notes", b""),
                          ("local.sqlite3-wal", b""), ("meeting.eml", b""),
                          ("photo.png", b"mock"), ("renamed", b"%PDF-1.7"), ("unknown", b"abc\x00def"),
                          ("notes", b"\xff"), ("opaque", b"x" * (CHECKS["MAX_BYTES"] + 1)),
                          (".env.example", b"API_KEY=  populated")):
            with self.subTest(name=name):
                self.assertTrue(findings(Path(name), raw))
        self.assertEqual(findings(Path(".env.example"), b"# API_KEY=description\nAPI_KEY=\n"), [])

    def test_tracked_ignored_files_block_ci_without_disclosing_names_or_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "scripts" / SCANNER.name
            script.parent.mkdir()
            shutil.copyfile(SCANNER, script)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".gitignore").write_text("*.db\n")
            name = "fixture" + "@" + "mail.demo-company.dev.db"
            marker = "ghp_" + "a" * 35
            (root / name).write_text(marker)
            subprocess.run(["git", "-C", str(root), "add", "-f", "--", name], check=True)
            (root / name).write_text("changed after staging")
            staged = subprocess.run([sys.executable, "-B", str(script), "--staged"], capture_output=True, text=True)
            self.assertEqual(staged.returncode, 1)
            self.assertIn("GitHub credential", staged.stderr)
            self.assertNotIn(marker, staged.stderr)
            default = subprocess.run([sys.executable, "-B", str(script)], capture_output=True, text=True)
            self.assertEqual(default.returncode, 1)
            self.assertIn("private database", default.stderr)
            self.assertNotIn(name, default.stdout + default.stderr)
            self.assertNotIn(marker, default.stdout + default.stderr)
            local = subprocess.run([sys.executable, "-B", str(script), "--show-paths"],
                                   capture_output=True, text=True)
            self.assertEqual(local.returncode, 1)
            self.assertIn(name, local.stderr)
            self.assertNotIn(marker, local.stderr)
