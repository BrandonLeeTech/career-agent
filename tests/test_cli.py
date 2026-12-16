"""Offline end-to-end CLI checks with private temporary state only."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from career_agent.cli import main
from career_agent.config import source_root


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="career-agent-cli-tests-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "private state"
        self.profile = "synthetic"

    def call(self, *args: str, scoped: bool = True):
        stdout, stderr = StringIO(), StringIO()
        prefix = ["--home", str(self.home), "--profile", self.profile] if scoped else []
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(prefix + list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def initialize(self):
        code, stdout, stderr = self.call(
            "init", "--non-interactive", "--roles", "SDET,Test Platform", "--min-annual-cash", "1200000",
            "--skills", "Python,Docker", "--years", "4",
        )
        self.assertEqual(code, 0, stderr)
        return json.loads(stdout)

    def test_demo_is_offline_and_never_loads_real_profile(self):
        demo_dir = self.root / "demo output"
        demo_dir.mkdir()
        # If demo consulted this deliberately invalid profile it could not succeed.
        real_profile = self.home / self.profile
        real_profile.mkdir(parents=True)
        marker = real_profile / "config.json"
        marker.write_text("private sentinel: invalid config, do not read", encoding="utf-8")
        with patch("career_agent.demo.tempfile.mkdtemp", return_value=str(demo_dir)), \
                patch("career_agent.cli.profile_directory", side_effect=AssertionError("Real profile touched")), \
                patch("career_agent.cli.load_config", side_effect=AssertionError("Real profile loaded")), \
                patch("socket.create_connection", side_effect=AssertionError("Network attempted")), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("HTTP attempted")):
            code, stdout, stderr = self.call("demo", "--date", "2026-01-15")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["external_requests"], 0)
        self.assertFalse(result["real_profile_loaded"])
        self.assertGreater(result["selected"], 0)
        report = Path(result["report"])
        self.assertTrue(report.is_file())
        self.assertTrue(Path(result["json"]).is_file())
        self.assertIn(demo_dir, report.parents)
        self.assertNotIn("private sentinel", report.read_text(encoding="utf-8"))
        self.assertEqual(marker.read_text(), "private sentinel: invalid config, do not read")
        self.assertFalse((real_profile / "state.sqlite3").exists())

    def test_ui_reports_optional_dependency_without_reading_profile(self):
        with patch("career_agent.cli.importlib.util.find_spec", return_value=None), \
                patch("career_agent.cli.profile_directory", side_effect=AssertionError("Profile read")):
            code, _, stderr = self.call("ui", "--demo")
        self.assertEqual(code, 2)
        self.assertIn("Streamlit is optional", stderr)

    def test_ui_demo_launches_localhost_with_demo_environment(self):
        with patch("career_agent.cli.importlib.util.find_spec", return_value=object()), \
                patch("career_agent.cli.subprocess.call", return_value=0) as launch, \
                patch("career_agent.cli.profile_directory", side_effect=AssertionError("Profile read")):
            code, _, stderr = self.call("ui", "--demo", "--port", "8765")
        self.assertEqual(code, 0, stderr)
        command = launch.call_args.args[0]
        self.assertIn("--server.address", command)
        self.assertIn("127.0.0.1", command)
        self.assertIn("8765", command)
        self.assertEqual(launch.call_args.kwargs["env"]["CAREER_AGENT_UI_DEMO"], "1")

    def test_init_add_source_list_and_status_need_no_network(self):
        with patch("socket.create_connection", side_effect=AssertionError("Network attempted")), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("HTTP attempted")):
            created = self.initialize()
            code, stdout, stderr = self.call("sources", "add", "--provider", "greenhouse", "--board", "synthetic-board",
                                            "--company", "Example Employer")
            self.assertEqual(code, 0, stderr)
            self.assertFalse(json.loads(stdout)["verified_open"])
            code, stdout, stderr = self.call("sources", "list")
            self.assertEqual(code, 0, stderr)
            self.assertEqual(json.loads(stdout)[0]["board"], "synthetic-board")
            code, stdout, stderr = self.call("status")
            self.assertEqual(code, 0, stderr)
        status = json.loads(stdout)
        self.assertEqual(status["configured_sources"], 1)
        self.assertEqual(status["known_jobs"], 0)
        self.assertEqual(status["external_calls"], 0)
        config = Path(created["config"])
        self.assertEqual(config.parent, self.home.resolve() / self.profile)
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("OPENAI_API_KEY", config.read_text())

    def test_init_and_review_export_do_not_clobber(self):
        created = self.initialize()
        config = Path(created["config"])
        before = config.read_bytes()
        code, _, stderr = self.call("init", "--non-interactive", "--roles", "Changed", "--min-annual-cash", "999999")
        self.assertEqual(code, 2)
        self.assertIn("already exists", stderr)
        self.assertEqual(config.read_bytes(), before)
        target = self.root / "private-review.json"
        code, stdout, stderr = self.call("review", "export", "--output", str(target))
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout)["jobs"], 0)
        before = target.read_bytes()
        code, _, stderr = self.call("review", "export", "--output", str(target))
        self.assertEqual(code, 2)
        self.assertIn("exists", stderr)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_schedule_only_writes_a_reviewable_plist_without_secrets(self):
        self.initialize()
        target = self.root / "local schedule.plist"
        token = "synthetic-private-value-never-exported"
        with patch.dict(os.environ, {"SLACK_BOT_TOKEN": token, "OPENAI_API_KEY": token}), \
                patch("subprocess.run", side_effect=AssertionError("Scheduler installation attempted")), \
                patch("socket.create_connection", side_effect=AssertionError("Network attempted")):
            code, stdout, stderr = self.call("schedule", "--hour", "8", "--minute", "15", "--output", str(target))
        self.assertEqual(code, 0, stderr)
        response = json.loads(stdout)
        self.assertFalse(response["enabled"])
        data = plistlib.loads(target.read_bytes())
        self.assertEqual(data["StartCalendarInterval"], {"Hour": 8, "Minute": 15})
        self.assertFalse(data["RunAtLoad"])
        self.assertEqual(data["Label"], "local.career-agent.synthetic")
        self.assertNotIn("--notify", data["ProgramArguments"])
        self.assertNotIn("--confirm-send", data["ProgramArguments"])
        self.assertIn(str(self.home.resolve()), data["ProgramArguments"])
        self.assertNotIn(token, target.read_text())
        self.assertNotIn("SLACK_BOT_TOKEN", data["EnvironmentVariables"])
        code, _, _ = self.call("schedule", "--output", str(target))
        self.assertEqual(code, 2)

    def test_applications_survive_outside_recommendation_list_and_keep_first_submission(self):
        self.initialize()
        key = "greenhouse:example-board:42"
        code, stdout, stderr = self.call("applications", "add", "--job-key", key, "--status", "applied",
                                        "--date", "2026-01-15", "--company", "Example Employer", "--title", "Example SDET",
                                        "--url", "https://careers.example.test/job/42", "--note", "Synthetic confirmation")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout)["submitted_on"], "2026-01-15")
        code, _, stderr = self.call("applications", "add", "--job-key", key, "--status", "interview",
                                   "--date", "2026-01-16", "--note", "Synthetic interview confirmation")
        self.assertEqual(code, 0, stderr)
        code, stdout, stderr = self.call("applications", "list")
        self.assertEqual(code, 0, stderr)
        applications = json.loads(stdout)
        self.assertEqual(len(applications), 1)
        self.assertEqual(applications[0]["submitted_on"], "2026-01-15")
        self.assertEqual(applications[0]["status"], "interview")
        self.assertEqual(applications[0]["company"], "Example Employer")
        self.assertEqual(applications[0]["title"], "Example SDET")
        self.assertEqual(applications[0]["url"], "https://careers.example.test/job/42")
        code, _, stderr = self.call("applications", "add", "--job-key", key, "--status", "not_applied", "--date", "2026-01-17")
        self.assertEqual(code, 2)
        self.assertIn("cannot be downgraded", stderr)

    def test_private_state_cannot_be_placed_in_source_or_traversal_profile(self):
        repository_target = source_root() / "must-not-create-private-state"
        code, _, stderr = self.call("--home", str(repository_target), "init", "--non-interactive",
                                   "--roles", "SDET", "--min-annual-cash", "1200000", scoped=False)
        self.assertEqual(code, 2)
        self.assertIn("outside", stderr)
        self.assertFalse(repository_target.exists())
        code, _, stderr = self.call("--home", str(self.home), "--profile", "../escape", "init",
                                   "--non-interactive", "--roles", "SDET", "--min-annual-cash", "1200000", scoped=False)
        self.assertEqual(code, 2)
        self.assertIn("Profile", stderr)
        self.assertFalse(self.home.exists())

    def test_notifications_default_to_preview_and_openai_requires_explicit_consent(self):
        self.initialize()
        self.call("report")
        with patch("socket.create_connection", side_effect=AssertionError("Network attempted")), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("HTTP attempted")):
            code, stdout, stderr = self.call("notify")
            self.assertEqual(code, 0, stderr)
            self.assertIn("preview", stdout)
            code, _, stderr = self.call("analyze", "--provider", "openai", "--model", "synthetic-model")
            self.assertEqual(code, 2)
            self.assertIn("--allow-remote-ai", stderr)


class InstallerTests(unittest.TestCase):
    def test_actual_installed_package_runs_demo_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="career-agent-install-tests-") as directory:
            parent = Path(directory)
            destination = parent / "developer directory" / "career-agent"
            install = subprocess.run(
                ["bash", str(source_root() / "scripts" / "install-local.sh"), str(destination)],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(install.returncode, 0, install.stderr)
            launcher = destination / "bin" / "career-agent"
            demo = subprocess.run([str(launcher), "demo", "--date", "2026-01-15"],
                                  capture_output=True, text=True, timeout=30, cwd=parent)
            self.assertEqual(demo.returncode, 0, demo.stderr)
            payload = json.loads(demo.stdout)
            self.assertEqual(payload["external_requests"], 0)
            self.assertFalse(payload["real_profile_loaded"])
            self.assertGreater(payload["selected"], 0)
            report = Path(payload["report"])
            self.assertTrue(report.is_file())
            # The demo creates its own dedicated temp root outside the install directory.
            demo_root = report.parents[2]
            if demo_root.name.startswith("career-agent-demo-"):
                shutil.rmtree(demo_root)
            marker = destination / "do-not-overwrite.txt"
            marker.write_text("preserve", encoding="utf-8")
            repeated = subprocess.run(
                ["bash", str(source_root() / "scripts" / "install-local.sh"), str(destination)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(marker.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
