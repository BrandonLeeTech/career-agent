"""Isolated daily-flow regressions; network/Slack senders are replaced by fakes."""

import copy
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career_agent.config import UserError, default_config
from career_agent.evidence import review_context_hash
from career_agent.pipeline import _diff, analyze, build_snapshot, notify
from career_agent.state import Store, content_hash
from test_core import DAY, NOW, completed_review, job_example


def row_example(job_id="1", score=80):
    job = job_example(job_id)
    return {"job": job, "assessment": {"score": score, "reasons": [], "disposition": "selected"}}


class DailyDiffTest(unittest.TestCase):
    def test_first_snapshot_is_initial_not_fake_yesterday_changes(self):
        current = {"date": DAY, "selected": [row_example()]}
        changes = _diff(None, current, {}, 7)
        self.assertIsNone(changes["baseline_date"])
        self.assertFalse(changes["comparable_to_yesterday"])
        self.assertEqual(changes["added"][0]["kind"], "initial_snapshot")
        self.assertEqual(changes["exits"], [])

    def test_gap_never_moves_first_observed_exit_backwards(self):
        previous = {"date": "2030-01-08", "selected": [row_example()], "changes": {"watchlist": []}}
        current = {"date": DAY, "selected": []}
        changes = _diff(previous, current, {}, 7)
        self.assertEqual(changes["baseline_date"], "2030-01-08")
        self.assertFalse(changes["comparable_to_yesterday"])
        self.assertEqual(changes["exits"][0]["first_exit"], DAY)
        self.assertEqual(changes["exits"][0]["exit_code"], "unverified")
        self.assertEqual(changes["watchlist"][0]["days"], 1)

    def test_watch_expires_on_seventh_calendar_day_and_retains_first_exit(self):
        previous = {"date": DAY, "selected": [row_example()], "changes": {"watchlist": []}}
        for offset in range(1, 8):
            current = {"date": (date.fromisoformat(DAY) + timedelta(days=offset)).isoformat(), "selected": []}
            changes = _diff(previous, current, {}, 7)
            if offset < 7:
                self.assertEqual(changes["watchlist"][0]["first_exit"], "2030-01-11")
                self.assertEqual(changes["watchlist"][0]["days"], offset)
                self.assertEqual(changes["watchlist"][0]["continuous_days"], offset)
            else:
                self.assertEqual(changes["watchlist"], [])
                self.assertEqual(changes["expired"][0]["days"], 7)
                self.assertEqual(changes["expired"][0]["first_exit"], "2030-01-11")
            previous = current | {"changes": changes}

    def test_gap_does_not_extend_max_calendar_tracking_window(self):
        previous = {"date": DAY, "selected": [row_example()], "changes": {"watchlist": []}}
        current = {"date": "2030-01-11", "selected": []}
        previous = current | {"changes": _diff(previous, current, {}, 7)}
        changes = _diff(previous, {"date": "2030-01-18", "selected": []}, {}, 7)
        self.assertFalse(changes["comparable_to_yesterday"])
        self.assertEqual(changes["watchlist"], [])
        self.assertEqual(changes["expired"][0]["days"], 8)
        self.assertEqual(changes["expired"][0]["continuous_days"], 1)
        self.assertNotIn("7 consecutive observed", changes["expired"][0]["removal_reason"])

    def test_return_to_selection_removes_watch(self):
        previous = {"date": DAY, "selected": [row_example()], "changes": {"watchlist": []}}
        absent = {"date": "2030-01-11", "selected": []}
        absent["changes"] = _diff(previous, absent, {}, 7)
        changes = _diff(absent, {"date": "2030-01-12", "selected": [row_example()]}, {}, 7)
        self.assertEqual(changes["watchlist"], [])
        self.assertEqual(changes["expired"], [])

    def test_unknown_posting_is_watched_not_declared_closed(self):
        previous = {"date": DAY, "selected": [row_example()], "changes": {"watchlist": []}}
        row = row_example()
        row["assessment"] = {"disposition": "pending", "score": 80, "exit_code": "unverified",
                             "reasons": ["Original page could not be verified; closure is unknown."]}
        changes = _diff(previous, {"date": "2030-01-11", "selected": []}, {row["job"]["key"]: row}, 7)
        self.assertEqual(changes["exits"][0]["exit_code"], "unverified")
        self.assertEqual(len(changes["watchlist"]), 1)
        self.assertEqual(changes["expired"], [])

    def test_explicit_closure_can_remove_immediately(self):
        previous = {"date": DAY, "selected": [row_example()], "changes": {"watchlist": []}}
        row = row_example()
        row["assessment"] = {"disposition": "excluded", "score": None, "exit_code": "closed",
                             "reasons": ["Explicit employer closure evidence."]}
        changes = _diff(previous, {"date": "2030-01-11", "selected": []}, {row["job"]["key"]: row}, 7)
        self.assertEqual(changes["exits"][0]["exit_code"], "closed")
        self.assertEqual(changes["watchlist"], [])

    def test_score_exit_retains_old_and_new_values(self):
        old = row_example(score=80)
        current = row_example(score=69)
        current["assessment"].update(disposition="excluded", exit_code="below_score", reasons=["Score 69 below 70."])
        previous = {"date": DAY, "selected": [old], "changes": {"watchlist": []}}
        result = _diff(previous, {"date": "2030-01-11", "selected": []}, {current["job"]["key"]: current}, 7)
        self.assertEqual((result["exits"][0]["old_score"], result["exits"][0]["new_score"]), (80, 69))


class PipelineStateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "private-profile")
        self.config = default_config(["SDET"], 1_100_000, ["Python"], 3)
        self.config["sources"] = [{"provider": "greenhouse", "board": "fictional", "company": "Fictional Technology"}]
        self.job = job_example()
        self.record(self.job)
        review = completed_review(self.job)
        review["profile_context_hash"] = review_context_hash(self.config)
        self.store.save_reviews([review])

    def tearDown(self):
        self.store.conn.close()
        self.temp.cleanup()

    def record(self, job):
        self.store.record_collection({"source_key": "greenhouse:fictional", "complete": True,
                                      "jobs": [job], "errors": []}, job["verified_at"])

    def test_same_day_build_is_immutable_and_does_not_invent_application_state(self):
        first = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(len(first["selected"]), 1)
        self.assertEqual(first["selected"][0]["application_status"], "unknown")
        review = completed_review(self.job)
        review["scores"]["technical"]["value"] = 0
        self.store.save_reviews([review])
        second = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(first, second)
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM snapshots").fetchone()[0], 1)

    def test_changed_profile_or_jd_invalidate_analysis_cache(self):
        calls = []

        def fake(job, profile, **kwargs):
            calls.append((job["content_hash"], tuple(profile["skills"]), profile["years_experience"]))
            return {"status": "ok", "provider": "mock", "advisory_only": True, "summary": "Fictional advice"}

        self.assertEqual(analyze(self.store, self.config, analyzer=fake)["analyzed"], 1)
        self.assertEqual(analyze(self.store, self.config, analyzer=fake)["cached"], 1)
        self.config["profile"]["skills"].append("SQL")
        self.assertEqual(analyze(self.store, self.config, analyzer=fake)["analyzed"], 1)
        self.config["profile"]["years_experience"] = 4
        self.assertEqual(analyze(self.store, self.config, analyzer=fake)["analyzed"], 1)
        self.job["description"] += "; Linux platform responsibility"
        self.record(self.job)
        self.assertEqual(analyze(self.store, self.config, analyzer=fake)["analyzed"], 1)
        self.assertEqual(len(calls), 4)

    def test_failed_reanalysis_never_attaches_old_profile_advice(self):
        analyze(self.store, self.config, analyzer=lambda *_a, **_k: {
            "status": "ok", "provider": "mock", "advisory_only": True, "summary": "OLD profile advice"})
        self.config["profile"]["skills"] = ["Python", "SQL"]
        analyze(self.store, self.config, analyzer=lambda *_a, **_k: {"status": "unavailable"})
        snapshot = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(snapshot["selected"], [])
        self.assertIsNone(snapshot["pending"][0]["analysis"])

    def test_changed_candidate_context_requires_human_review(self):
        self.config["profile"]["years_experience"] = 4
        snapshot = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(snapshot["selected"], [])
        self.assertEqual(snapshot["exceptions"], [])
        self.assertIsNone(snapshot["pending"][0]["assessment"]["score"])
        self.assertIn("profile", snapshot["pending"][0]["assessment"]["reasons"][0])

    def test_legacy_unbound_review_cannot_select_live_job(self):
        self.store.save_reviews([completed_review(self.job)])
        snapshot = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(snapshot["selected"], [])
        self.assertEqual(len(snapshot["pending"]), 1)

    def test_fictional_demo_does_not_require_candidate_binding(self):
        self.store.save_reviews([completed_review(self.job)])
        snapshot = build_snapshot(self.store, self.config, DAY, is_demo=True)
        self.assertEqual(len(snapshot["selected"]), 1)
        self.assertTrue(snapshot["is_demo"])

    def test_pay_target_change_rechecks_gates_without_invalidating_fit_review(self):
        self.config["policy"]["min_annual_cash"] = 1_300_000
        snapshot = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(snapshot["selected"], [])
        self.assertEqual(len(snapshot["excluded"]), 1)
        self.assertEqual(snapshot["excluded"][0]["assessment"]["score"], 80)

    def test_failed_reanalysis_never_attaches_old_jd_advice(self):
        analyze(self.store, self.config, analyzer=lambda *_a, **_k: {
            "status": "ok", "provider": "mock", "advisory_only": True, "summary": "OLD JD advice"})
        self.job["description"] = "A different role with new requirements"
        self.record(self.job)
        analyze(self.store, self.config, analyzer=lambda *_a, **_k: {"status": "unavailable"})
        snapshot = build_snapshot(self.store, self.config, DAY)
        self.assertIsNone(snapshot["pending"][0]["analysis"])

    def test_dry_run_and_demo_do_not_send_or_reserve(self):
        snapshot = build_snapshot(self.store, self.config, DAY)

        def forbidden(*_args, **_kwargs):
            self.fail("No external send expected")

        self.assertEqual(notify(self.store, snapshot, profile="fictional", sender=forbidden)["outcome"], "preview")
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM deliveries").fetchone()[0], 0)
        snapshot["is_demo"] = True
        with self.assertRaises(UserError):
            notify(self.store, snapshot, profile="fictional", confirm_send=True, sender=forbidden)

    def test_unknown_delivery_blocks_rerun_even_if_destination_changes(self):
        snapshot = build_snapshot(self.store, self.config, DAY)
        calls = []

        def uncertain(text, **kwargs):
            calls.append(kwargs["channel"])
            return {"outcome": "unknown", "reason": "Timeout after send"}

        with patch.dict("os.environ", {"SLACK_BOT_TOKEN": "fictional-token", "CAREER_AGENT_SLACK_CHANNEL": "DFAKE123"}):
            first = notify(self.store, snapshot, profile="fictional", confirm_send=True, sender=uncertain)
            second = notify(self.store, snapshot, profile="fictional", confirm_send=True, sender=uncertain)
            with patch.dict("os.environ", {"CAREER_AGENT_SLACK_CHANNEL": "DOTHER123"}):
                third = notify(self.store, snapshot, profile="fictional", confirm_send=True, sender=uncertain)
        self.assertEqual(first["outcome"], "unknown")
        self.assertEqual(second["outcome"], "blocked")
        self.assertEqual(third["outcome"], "blocked")
        self.assertEqual(len(calls), 1)

    def test_crash_after_reservation_requires_manual_reconciliation(self):
        snapshot = build_snapshot(self.store, self.config, DAY)
        key = f"career-daily:fictional:{DAY}"
        self.store.reserve_delivery(key, "DFAKE123", "previous payload")
        with patch.dict("os.environ", {"SLACK_BOT_TOKEN": "fictional-token", "CAREER_AGENT_SLACK_CHANNEL": "DFAKE123"}):
            result = notify(self.store, snapshot, profile="fictional", confirm_send=True,
                            sender=lambda *_a, **_k: self.fail("Reserved send must not run"))
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["state"], "inflight")

    def retire_after_watch_window(self):
        self.store.add_application(self.job["key"], "applied", DAY)
        first = build_snapshot(self.store, self.config, DAY)
        self.assertEqual(len(first["selected"]), 1)
        review = self.store.reviews()[self.job["key"]]
        review["salary"]["monthly_base_min"] = 50_000
        self.store.save_reviews([review])
        for offset in range(1, 8):
            current_day = (date.fromisoformat(DAY) + timedelta(days=offset)).isoformat()
            self.job["verified_at"] = current_day + "T00:00:00+00:00"
            self.record(self.job)
            snapshot = build_snapshot(self.store, self.config, current_day)
        return snapshot

    def test_expired_candidate_disappears_from_later_lists_but_application_remains(self):
        expired = self.retire_after_watch_window()
        self.assertEqual(len(expired["changes"]["expired"]), 1)
        self.assertEqual(expired["excluded"], [])
        self.assertEqual(self.store.retired_candidates()[self.job["key"]]["retired_on"], "2030-01-17")
        self.job["verified_at"] = "2030-01-18T00:00:00+00:00"
        self.record(self.job)
        day8 = build_snapshot(self.store, self.config, "2030-01-18")
        self.assertEqual(day8["pending"], [])
        self.assertEqual(day8["excluded"], [])
        self.assertEqual(day8["changes"]["watchlist"], [])
        self.assertEqual(day8["applications"][0]["submitted_on"], DAY)
        self.assertEqual(len(self.store.snapshot(DAY)["selected"]), 1)

    def test_changed_jd_revives_retired_candidate_for_review(self):
        self.retire_after_watch_window()
        self.job["verified_at"] = "2030-01-18T00:00:00+00:00"
        self.job["description"] += "; new backend platform responsibilities"
        self.record(self.job)
        snapshot = build_snapshot(self.store, self.config, "2030-01-18")
        self.assertEqual(len(snapshot["pending"]), 1)
        self.assertNotIn(self.job["key"], self.store.retired_candidates())

    def test_new_human_review_revives_retired_candidate(self):
        self.retire_after_watch_window()
        review = self.store.reviews()[self.job["key"]]
        review["salary"]["checked_on"] = "2030-01-18"
        review["salary"]["note"] = "Human reviewed a new source; still below the target."
        self.store.save_reviews([review])
        self.job["verified_at"] = "2030-01-18T00:00:00+00:00"
        self.record(self.job)
        snapshot = build_snapshot(self.store, self.config, "2030-01-18")
        self.assertEqual(len(snapshot["excluded"]), 1)
        self.assertNotIn(self.job["key"], self.store.retired_candidates())

    def test_source_status_change_revives_retired_candidate_without_claiming_closure(self):
        self.retire_after_watch_window()
        self.store.record_collection({"source_key": "greenhouse:fictional", "complete": False,
                                      "jobs": [], "errors": ["Network failed"]}, "2030-01-18T00:00:00+00:00")
        snapshot = build_snapshot(self.store, self.config, "2030-01-18")
        visible = snapshot["pending"] + snapshot["excluded"]
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["job"]["status"], "unknown")
        self.assertNotIn(self.job["key"], self.store.retired_candidates())

    def test_requalified_selection_is_not_hidden_by_retirement(self):
        self.retire_after_watch_window()
        self.config["policy"]["min_annual_cash"] = 500_000
        self.job["verified_at"] = "2030-01-18T00:00:00+00:00"
        self.record(self.job)
        snapshot = build_snapshot(self.store, self.config, "2030-01-18")
        self.assertEqual(len(snapshot["selected"]), 1)
        self.assertNotIn(self.job["key"], self.store.retired_candidates())


if __name__ == "__main__":
    unittest.main()
