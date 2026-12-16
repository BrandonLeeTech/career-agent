"""Installer behavior from arbitrary source paths without user-specific paths.

Every case operates on its own source copy and private temporary directory.
No test installs Python, contacts a package index, or writes to the real repo.
"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv

from career_agent.config import source_root


class PortableInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="career-agent-portability-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source project's folder" / "career-agent"
        shutil.copytree(
            source_root(), self.source,
            ignore=shutil.ignore_patterns(".agents", ".claude", ".venv", "bin", ".git", "__pycache__", "*.pyc", ".pytest_cache"),
        )
        self.bash = shutil.which("bash")
        self.assertIsNotNone(self.bash)
        self.script = self.source / "scripts" / "install-local.sh"
        self.env = dict(os.environ)
        self.env.pop("CAREER_AGENT_PYTHON", None)

    def install(self, *arguments: str, env: dict | None = None, cwd: Path | None = None):
        return subprocess.run(
            [self.bash, str(self.script), *arguments],
            cwd=cwd or self.source, env=env or self.env,
            capture_output=True, text=True, timeout=60,
        )

    def check_launcher(self, directory: Path):
        launcher = directory / "bin" / "career-agent"
        self.assertTrue(launcher.is_file())
        result = subprocess.run(
            [str(launcher), "--version"], cwd=self.root,
            capture_output=True, text=True, timeout=20, env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout.strip(), r"^\d+\.\d+\.\d+")

    def controlled_path(self) -> tuple[Path, dict]:
        """No accidental Python/Homebrew fallback from the machine running CI."""
        commands = self.root / "controlled path"
        commands.mkdir()
        for name in ("bash", "dirname", "uname"):
            binary = shutil.which(name)
            if binary:
                (commands / name).symlink_to(binary)
        env = dict(self.env)
        env["PATH"] = str(commands)
        return commands, env

    @staticmethod
    def wrapper(path: Path, *, supported: bool) -> None:
        if supported:
            body = f"#!/bin/sh\nexec {shlex.quote(sys.executable)} \"$@\"\n"
        else:
            # The installer's version probe must reject this executable; it must
            # not be used to execute the Python installation body afterwards.
            body = "#!/bin/sh\nprintf 'Synthetic Python 3.9: unsupported\\n' >&2\nexit 1\n"
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def test_default_installs_in_place_and_runs_relative_launcher(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_launcher(self.source)
        result = subprocess.run(
            ["./bin/career-agent", "--version"], cwd=self.source,
            capture_output=True, text=True, timeout=20, env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        launcher_text = (self.source / "bin" / "career-agent").read_text()
        self.assertNotIn(str(self.source), launcher_text)

    def test_explicit_source_destination_is_supported(self):
        result = self.install(str(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_launcher(self.source)

    def test_repeat_in_place_keeps_environment_and_unrelated_files(self):
        initial = self.install()
        self.assertEqual(initial.returncode, 0, initial.stderr)
        marker = self.source / ".venv" / "keep-installed-packages.txt"
        marker.write_text("keep existing environment", encoding="utf-8")
        source_marker = self.source / "user-note.txt"
        source_marker.write_text("preserve unrelated source", encoding="utf-8")
        cfg = self.source / ".venv" / "pyvenv.cfg"
        original = cfg.read_bytes()
        repeated = self.install()
        self.assertEqual(repeated.returncode, 0, repeated.stderr)
        self.assertEqual(marker.read_text(), "keep existing environment")
        self.assertEqual(source_marker.read_text(), "preserve unrelated source")
        self.assertEqual(cfg.read_bytes(), original)
        self.check_launcher(self.source)

    def test_healthy_user_created_virtual_environment_can_be_reused(self):
        environment = self.source / ".venv"
        venv.EnvBuilder(with_pip=False, symlinks=False).create(environment)
        cfg = environment / "pyvenv.cfg"
        original = cfg.read_bytes()
        marker = environment / "user-installed-dependency.txt"
        marker.write_text("keep user environment", encoding="utf-8")
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(cfg.read_bytes(), original)
        self.assertEqual(marker.read_text(), "keep user environment")
        self.assertIn("reused", result.stdout)
        self.check_launcher(self.source)

    def test_script_location_is_used_when_invoked_from_another_directory(self):
        other = self.root / "unrelated working directory"
        other.mkdir()
        result = self.install(cwd=other)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_launcher(self.source)
        self.assertFalse((other / "bin").exists())
        self.assertFalse((other / ".venv").exists())

    def test_old_default_python_is_skipped_for_supported_versioned_binary(self):
        commands, env = self.controlled_path()
        self.wrapper(commands / "python3", supported=False)
        self.wrapper(commands / "python3.12", supported=True)
        result = self.install(env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_launcher(self.source)

    def test_explicit_unsupported_interpreter_does_not_silently_fallback(self):
        commands, env = self.controlled_path()
        self.wrapper(commands / "python3", supported=True)
        old = commands / "old interpreter"
        self.wrapper(old, supported=False)
        env["CAREER_AGENT_PYTHON"] = str(old)
        result = self.install(env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("3.11", result.stderr + result.stdout)
        self.assertIn("CAREER_AGENT_PYTHON", result.stderr + result.stdout)
        self.assertFalse((self.source / ".venv").exists())
        self.assertFalse((self.source / "bin" / "career-agent").exists())

    def test_no_supported_python_has_actionable_error_and_no_partial_launcher(self):
        commands, env = self.controlled_path()
        self.wrapper(commands / "python3", supported=False)
        result = self.install(env=env)
        self.assertNotEqual(result.returncode, 0)
        message = result.stderr + result.stdout
        self.assertIn("3.11", message)
        self.assertIn("CAREER_AGENT_PYTHON", message)
        self.assertFalse((self.source / ".venv").exists())
        self.assertFalse((self.source / "bin" / "career-agent").exists())

    def test_copy_includes_launchers_and_checks(self):
        destination = self.root / "clean installation"
        result = self.install(str(destination))
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ("Start.command", "Start.cmd", "SECURITY.md", "CONTRIBUTING.md",
                     ".githooks/pre-commit", ".githooks/pre-push"):
            self.assertTrue((destination / name).is_file(), name)
        self.check_launcher(destination)

    def test_copy_to_other_nonempty_destination_still_refuses_overwrite(self):
        destination = self.root / "another existing project"
        destination.mkdir()
        sentinel = destination / "keep.txt"
        sentinel.write_text("untouched", encoding="utf-8")
        result = self.install(str(destination))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sentinel.read_text(), "untouched")
        self.assertFalse((destination / ".venv").exists())

    def test_custom_launcher_is_not_overwritten(self):
        directory = self.source / "bin"
        directory.mkdir()
        launcher = directory / "career-agent"
        launcher.write_text("#!/bin/sh\nprintf 'custom launcher\\n'\n", encoding="utf-8")
        original = launcher.read_bytes()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(launcher.read_bytes(), original)

    def test_unrecognized_environment_is_not_overwritten(self):
        environment = self.source / ".venv"
        environment.mkdir()
        marker = environment / "unknown-data.txt"
        marker.write_text("not a recognized virtual environment", encoding="utf-8")
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), "not a recognized virtual environment")
        self.assertFalse((environment / "pyvenv.cfg").exists())


if __name__ == "__main__":
    unittest.main()
