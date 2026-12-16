"""Public-source -> private evidence -> report, without any network or real data."""

import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from career_agent.cli import main
from career_agent.config import local_day
from career_agent.demo import fixture_job, fixture_review
from career_agent.state import Store


class EvidenceWorkflowTest(unittest.TestCase):
    def test_review_import_and_stale_candidate_context(self):
        with tempfile.TemporaryDirectory(prefix="career-review-workflow-") as root:
            home = Path(root) / "private"
            directory = home / "sample"
            def call(*arguments):
                output, errors = StringIO(), StringIO()
                with redirect_stdout(output), redirect_stderr(errors):
                    code = main(["--home", str(home), "--profile", "sample", *arguments])
                self.assertEqual(code, 0, errors.getvalue())
                return json.loads(output.getvalue())
            call("init", "--non-interactive", "--roles", "SDET", "--min-annual-cash", "1200000", "--skills", "Python", "--years", "4")
            day = local_day("Asia/Taipei")
            job = fixture_job(10, "Example Employer", "SDET", day)
            job["is_fixture"] = False  # Simulated official ATS response, not a real job.
            with Store(directory) as store:
                store.record_collection({"source_key": "demo:synthetic", "complete": True, "jobs": [job], "errors": []}, job["verified_at"])
                normalized = store.jobs()[0]
            review_path = Path(root) / "review.json"
            call("review", "export", "--output", str(review_path))
            document = json.loads(review_path.read_text())
            reviewed = fixture_review(normalized, day)
            reviewed["profile_context_hash"] = document["profile_context_hash"]
            document["jobs"] = [reviewed]
            review_path.write_text(json.dumps(document))
            self.assertEqual(call("review", "import", str(review_path))["imported"], 1)
            self.assertEqual(call("report")["selected"], 1)
            # Changing candidate settings cannot launder yesterday's human fit decision.
            config_path = directory / "config.json"
            config = json.loads(config_path.read_text())
            config["profile"]["years_experience"] = 0
            config_path.write_text(json.dumps(config))
            output, errors = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = main(["--home", str(home), "--profile", "sample", "review", "import", str(review_path)])
            self.assertEqual(code, 2)
            self.assertIn("different candidate settings", errors.getvalue())
            # The old report is still the old immutable report; it isn't retrospectively rewritten.
            self.assertEqual(call("report")["selected"], 1)
            fresh_path = Path(root) / "fresh-review.json"
            call("review", "export", "--output", str(fresh_path))
            fresh = json.loads(fresh_path.read_text())
            self.assertIsNone(fresh["jobs"][0]["facts"]["experience_eligible"]["value"])


if __name__ == "__main__":
    unittest.main()
