"""UI data safety and offline fixture checks; no Streamlit install required."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from career_agent.config import default_config, save_json
from career_agent.state import Store
from career_agent.ui_data import demo_data, live_data


class UiDataTests(unittest.TestCase):
    def test_demo_is_synthetic_and_does_not_touch_profile_or_network(self):
        data = demo_data()
        self.assertEqual(data["mode"], "Demo")
        self.assertIsNone(data["profile"])
        self.assertTrue(all("example.test" in job["url"] for job in data["jobs"]))
        self.assertIn("Synthetic", data["notice"])

    def test_live_reads_existing_database_and_does_not_modify_it(self):
        with tempfile.TemporaryDirectory(prefix="career-agent-ui-test-") as tmp:
            home = Path(tmp)
            profile = home / "demo"
            profile.mkdir()
            save_json(profile / "config.json", default_config(["SDET"], 1000000, ["Python"], 3))
            with Store(profile) as store:
                store.record_collection({"source_key": "greenhouse:sample", "complete": True, "jobs": [{"key": "greenhouse:sample:1", "provider": "greenhouse", "company": "Example", "title": "SDET", "url": "https://example.test/job", "status": "open"}], "errors": []}, "2026-12-07T00:00:00+00:00")
                store.add_application("greenhouse:sample:1", "applied", "2026-12-07", metadata={"company": "Example", "title": "SDET", "url": "https://example.test/job"})
            db = profile / "state.sqlite3"
            before = (db.stat().st_size, db.stat().st_mtime_ns)
            data = live_data("demo", str(home))
            after = (db.stat().st_size, db.stat().st_mtime_ns)
            self.assertEqual(data["mode"], "Live")
            self.assertEqual(len(data["jobs"]), 1)
            self.assertEqual(len(data["applications"]), 1)
            self.assertEqual(before, after)

    def test_live_mode_does_not_create_missing_database(self):
        with tempfile.TemporaryDirectory(prefix="career-agent-ui-test-") as tmp:
            home = Path(tmp)
            profile = home / "demo"
            profile.mkdir()
            save_json(profile / "config.json", default_config(["SDET"], 1000000, [], 0))
            data = live_data("demo", str(home))
            self.assertEqual(data["jobs"], [])
            self.assertFalse((profile / "state.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
