"""Behavioral tests for evidence gates, privacy, and durable state.

All profiles and evidence links in this file are wholly fictional. Temporary
private data is created outside the repository and removed by unittest cleanup.
"""

import copy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career_agent.config import (
    UserError, atomic_write, default_config, outside_repository,
    profile_directory, source_root, validate_config,
)
from career_agent.evidence import (
    REMOTE_WEIGHTS, WEIGHTS, assess, review_context_hash, review_template, salary_minimum, validate_reviews,
)
from career_agent.state import Store, candidate_fingerprint, content_hash


DAY = "2030-01-10"
NOW = DAY + "T00:00:00+00:00"


def job_example(job_id="1"):
    job = {
        "key": f"greenhouse:fictional:{job_id}", "provider": "greenhouse", "board": "fictional",
        "external_id": job_id, "company": "Fictional Technology", "title": "SDET",
        "url": f"https://example.test/jobs/{job_id}", "location": "Taipei",
        "workplace": "onsite", "employment_type": "full-time", "description": "Python test platform",
        "verified_at": NOW, "status": "open", "is_fixture": True,
    }
    job["content_hash"] = content_hash(job)
    return job


def documented(value, *, checked_on=DAY):
    return {"value": value, "source_url": "https://example.test/evidence", "checked_on": checked_on,
            "note": "Fictional source reviewed for an isolated test."}


def completed_review(job=None):
    job = job or job_example()
    review = review_template(job)
    for fact in ("engineering_role", "location_eligible", "degree_eligible", "experience_eligible",
                 "non_gambling", "employment_confirmed"):
        review["facts"][fact] = documented(True)
    review["facts"]["headcount"] = documented(500)
    review["facts"]["headcount_scope"] = documented("taiwan_operating_entity")
    review["facts"]["remote_taiwan"] = documented(False)
    review["scores"] = {key: documented(80) for key in WEIGHTS}
    review["remote_scores"] = {key: documented(80) for key in REMOTE_WEIGHTS}
    review["salary"].update({"currency": "TWD", "monthly_base_min": 100_000,
                              "guaranteed_months": 12, "guaranteed_bonus": 0,
                              "source_url": "https://example.test/compensation", "checked_on": DAY,
                              "note": "Fictional documented base pay; twelve guaranteed months."})
    review["career_ceiling"] = documented(80)
    review["hiring_difficulty"] = documented(60)
    return review


def policy_example():
    return default_config(["SDET"], 1_100_000, ["Python"], 3)["policy"]


class EvidenceGatesTest(unittest.TestCase):
    def test_all_dated_conditions_and_salary_select(self):
        result = assess(job_example(), completed_review(), policy_example(), DAY)
        self.assertEqual(result["disposition"], "selected")
        self.assertEqual(result["score"], 80)
        self.assertEqual(result["guaranteed_annual_cash"], 1_200_000)
        self.assertIsNone(result["remote_score"])

    def test_variable_bonus_and_equity_never_meet_cash_gate(self):
        review = completed_review()
        review["salary"].update({"monthly_base_min": 90_000, "variable_bonus": 1_000_000,
                                 "equity_crypto": 10_000_000, "market_estimate": 2_000_000,
                                 "negotiation_target": 2_500_000})
        result = assess(job_example(), review, policy_example(), DAY)
        self.assertEqual(result["guaranteed_annual_cash"], 1_080_000)
        self.assertEqual(result["disposition"], "excluded")

    def test_unconfirmed_bonus_months_do_not_count(self):
        review = completed_review()
        review["salary"].update({"monthly_base_min": 80_000, "guaranteed_months": None,
                                 "variable_bonus": "historically 2–4 months"})
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "pending")
        review["salary"]["guaranteed_months"] = 14
        self.assertEqual(salary_minimum(review, policy_example(), DAY), 1_120_000)

    def test_conflicting_salary_components_remain_unknown(self):
        review = completed_review()
        review["salary"]["annual_guaranteed_min"] = 1_500_000
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        review["salary"]["annual_guaranteed_min"] = 1_200_000
        self.assertEqual(salary_minimum(review, policy_example(), DAY), 1_200_000)

    def test_arithmetic_overflow_cannot_create_infinite_guaranteed_pay(self):
        review = completed_review()
        review["salary"]["monthly_base_min"] = 1e308
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "pending")
        review = completed_review()
        review["salary"].update({"currency": "USD", "fx_to_target": 1e308,
                                 "fx_source_url": "https://example.test/fx", "fx_checked_on": DAY})
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))

    def test_huge_json_integer_is_unconfirmed_not_a_crash(self):
        review = completed_review()
        review["salary"]["monthly_base_min"] = 10**400
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        review["scores"]["technical"]["value"] = 10**400
        with self.assertRaises(UserError):
            validate_reviews({"schema_version": 1, "jobs": [review]}, [job_example()])

    def test_review_binding_tracks_candidate_context_not_pay_target(self):
        config = default_config(["SDET"], 1_100_000, ["Python"], 3)
        original = review_context_hash(config)
        config["policy"]["min_annual_cash"] = 1_500_000
        self.assertEqual(review_context_hash(config), original)
        for field, value in (("skills", ["Python", "SQL"]), ("years_experience", 4),
                             ("regions", ["Taiwan remote"]), ("roles", ["SDET", "SRE"])):
            changed = copy.deepcopy(config)
            changed["profile"][field] = value
            self.assertNotEqual(review_context_hash(changed), original)

    def test_estimate_without_official_guarantee_stays_pending(self):
        review = completed_review()
        review["salary"].update({"monthly_base_min": None, "annual_guaranteed_min": None,
                                 "market_estimate": 2_000_000})
        result = assess(job_example(), review, policy_example(), DAY)
        self.assertEqual(result["disposition"], "pending")
        self.assertIsNone(result["guaranteed_annual_cash"])

    def test_foreign_pay_requires_fresh_sourced_fx(self):
        review = completed_review()
        review["salary"].update({"currency": "USD", "monthly_base_min": 4_000})
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        review["salary"].update({"fx_to_target": 31, "fx_source_url": "https://example.test/fx",
                                 "fx_checked_on": "2030-01-08"})
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))
        review["salary"]["fx_checked_on"] = DAY
        self.assertEqual(salary_minimum(review, policy_example(), DAY), 1_488_000)
        review["salary"]["fx_checked_on"] = "2030-01-11"
        self.assertIsNone(salary_minimum(review, policy_example(), DAY))

    def test_changed_jd_invalidates_old_review(self):
        job, review = job_example(), completed_review()
        job["description"] = "Now requires 8 years and a PhD"
        job["content_hash"] = content_hash(job)
        result = assess(job, review, policy_example(), DAY)
        self.assertEqual(result["disposition"], "pending")
        self.assertIsNone(result["score"])
        with self.assertRaises(UserError):
            validate_reviews({"schema_version": 1, "jobs": [review]}, [job])

    def test_missing_or_stale_original_verification_cannot_select(self):
        for status, timestamp in (("unknown", NOW), ("open", "2030-01-08T00:00:00Z")):
            job = job_example()
            job.update(status=status, verified_at=timestamp)
            result = assess(job, completed_review(), policy_example(), DAY)
            self.assertEqual(result["disposition"], "pending")
            self.assertEqual(result["exit_code"], "unverified")

    def test_70_boundary_and_below_are_distinct(self):
        review = completed_review()
        for score, disposition in ((70, "selected"), (69, "excluded")):
            review["scores"] = {key: documented(score) for key in WEIGHTS}
            result = assess(job_example(), review, policy_example(), DAY)
            self.assertEqual(result["disposition"], disposition)
            self.assertEqual(result["score"], score)

    def test_source_without_rationale_is_not_evidence(self):
        review = completed_review()
        review["scores"]["technical"]["note"] = ""
        result = assess(job_example(), review, policy_example(), DAY)
        self.assertEqual(result["disposition"], "pending")
        self.assertIsNone(result["score"])

    def test_parent_group_headcount_is_insufficient(self):
        review = completed_review()
        review["facts"]["headcount"] = documented(10_000)
        review["facts"]["headcount_scope"] = documented("parent_group")
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "pending")

    def test_small_international_remote_exception_requires_all_facts(self):
        review = completed_review()
        review["facts"]["headcount"] = documented(80)
        for fact in ("own_product", "international_company", "remote_taiwan", "strong_tech_growth", "reliable_business"):
            review["facts"][fact] = documented(True)
        result = assess(job_example(), review, policy_example(), DAY)
        self.assertEqual(result["disposition"], "exception")
        self.assertEqual(result["remote_score"], 80)
        review["facts"]["international_company"] = documented(False)
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "excluded")

    def test_size_exception_false_differs_from_unknown(self):
        review = completed_review()
        review["facts"]["headcount"] = documented(200)
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "pending")
        review["facts"]["mid_size_exception"] = documented(False)
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "excluded")
        review["facts"]["mid_size_exception"] = documented(True)
        policy = policy_example()
        policy["allow_mid_size_exception"] = False
        self.assertEqual(assess(job_example(), review, policy, DAY)["disposition"], "excluded")

    def test_gambling_is_excluded_even_with_strong_score(self):
        review = completed_review()
        review["facts"]["non_gambling"] = documented(False)
        self.assertEqual(assess(job_example(), review, policy_example(), DAY)["disposition"], "excluded")

    def test_explicit_fresh_closure_is_distinct_from_unknown(self):
        review = completed_review()
        review["facts"]["closed"] = documented(True)
        result = assess(job_example(), review, policy_example(), DAY)
        self.assertEqual(result["disposition"], "excluded")
        self.assertEqual(result["exit_code"], "closed")

    def test_nonfinite_scores_are_rejected_before_import(self):
        for invalid in (float("nan"), float("inf"), True, -1, 101):
            review = completed_review()
            review["scores"]["technical"]["value"] = invalid
            with self.assertRaises(UserError):
                validate_reviews({"schema_version": 1, "jobs": [review]}, [job_example()])


class PrivateFilesystemTest(unittest.TestCase):
    def test_private_output_inside_source_repository_is_rejected(self):
        with self.assertRaises(UserError):
            outside_repository(source_root() / "private-data" / "profile.json")

    def test_other_git_tree_and_worktree_git_file_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".git").mkdir()
            with self.assertRaises(UserError):
                outside_repository(root / "private" / "candidate.json")
            (root / ".git").rmdir()
            (root / ".git").write_text("gitdir: /fictional/elsewhere")
            with self.assertRaises(UserError):
                outside_repository(root / "private")

    def test_symlink_to_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            link = Path(temp) / "shortcut"
            link.symlink_to(source_root(), target_is_directory=True)
            with self.assertRaises(UserError):
                outside_repository(link / "candidate.json")

    def test_profile_names_cannot_escape_and_profiles_stay_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ("../candidate", "a/b", "", "."):
                with self.assertRaises(UserError):
                    profile_directory(name, temp)
            self.assertNotEqual(profile_directory("alice", temp), profile_directory("bob", temp))

    def test_atomic_no_clobber_and_private_permissions(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "private" / "report.md"
            atomic_write(path, "first", overwrite=False)
            with self.assertRaises(UserError):
                atomic_write(path, "second", overwrite=False)
            self.assertEqual(path.read_text(), "first")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_config_rejects_nonfinite_pay_and_oversized_company_limit(self):
        for field, value in (("min_annual_cash", float("nan")), ("min_annual_cash", float("inf")), ("max_companies", 21)):
            config = default_config(["SDET"], 1_100_000, ["Python"], 3)
            config["policy"][field] = value
            with self.assertRaises(UserError):
                validate_config(config)


class DurableStateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "private-profile")

    def tearDown(self):
        self.store.conn.close()
        self.temp.cleanup()

    def collect(self, jobs, *, complete=True, when=NOW):
        self.store.record_collection({"source_key": "greenhouse:fictional", "complete": complete,
                                      "jobs": jobs, "errors": [] if complete else ["network error"]}, when)

    def test_missing_job_becomes_unknown_not_closed(self):
        self.collect([job_example()])
        self.collect([], when="2030-01-11T00:00:00+00:00")
        job = self.store.jobs()[0]
        self.assertEqual(job["status"], "unknown")
        self.assertEqual(job["last_seen"], NOW)
        self.assertEqual(job["first_seen"], NOW)
        self.assertEqual(job["verified_at"], NOW)

    def test_failed_collection_does_not_delete_jobs(self):
        self.collect([job_example()])
        self.collect([], complete=False)
        self.assertEqual(len(self.store.jobs()), 1)
        self.assertEqual(self.store.jobs()[0]["status"], "unknown")
        self.assertFalse(self.store.fetches()[0]["complete"])

    def test_reappearing_job_preserves_first_seen(self):
        self.collect([job_example()])
        self.collect([], complete=False)
        job = job_example()
        job["verified_at"] = "2030-01-11T00:00:00+00:00"
        self.collect([job], when=job["verified_at"])
        actual = self.store.jobs()[0]
        self.assertEqual(actual["status"], "open")
        self.assertEqual(actual["first_seen"], NOW)
        self.assertEqual(actual["last_seen"], job["verified_at"])

    def test_same_day_snapshot_is_immutable(self):
        initial = {"date": DAY, "selected": [{"key": job_example()["key"], "score": 80}]}
        self.assertTrue(self.store.save_snapshot(initial))
        initial["selected"][0]["score"] = 99
        self.assertFalse(self.store.save_snapshot(initial))
        self.assertEqual(self.store.snapshot(DAY)["selected"][0]["score"], 80)
        self.assertEqual(self.store.previous_snapshot("2030-01-11")["date"], DAY)
        self.assertIsNone(self.store.previous_snapshot(DAY))

    def test_repeated_snapshot_cannot_mutate_retirement_state(self):
        job, review = job_example(), completed_review()
        retired = {"key": job["key"], "fingerprint": candidate_fingerprint(job, review), "retired_on": DAY}
        self.assertTrue(self.store.save_snapshot({"date": DAY, "selected": []}, retirements=[retired]))
        self.assertFalse(self.store.save_snapshot({"date": DAY, "selected": []}, reactivations=[job["key"]]))
        self.assertEqual(self.store.retired_candidates()[job["key"]]["retired_on"], DAY)
        changed_time = dict(job, verified_at="2030-01-11T00:00:00Z", last_seen="2030-01-11T00:00:00Z")
        self.assertEqual(candidate_fingerprint(changed_time, review), retired["fingerprint"])

    def test_applications_exist_independently_and_are_not_downgraded(self):
        key = job_example()["key"]
        self.store.add_application(key, "applied", DAY, "User confirmed submission")
        self.assertEqual(self.store.jobs(), [])
        self.collect([])
        self.assertEqual(self.store.applications()[0]["submitted_on"], DAY)
        for status in ("pending", "not_applied"):
            with self.assertRaises(UserError):
                self.store.add_application(key, status, "2030-01-11")
        self.store.add_application(key, "rejected", "2030-01-12", "User confirmed rejection")
        self.assertEqual(self.store.applications()[0]["submitted_on"], DAY)
        self.assertEqual(self.store.applications()[0]["status"], "rejected")
        self.assertEqual(self.store.conn.execute("SELECT count(*) FROM application_events").fetchone()[0], 2)

    def test_alias_deduplicates_application_platforms(self):
        self.store.add_alias("third-party:fictional:1", job_example()["key"])
        self.store.add_application("third-party:fictional:1", "applied", DAY)
        self.store.add_application(job_example()["key"], "interview", "2030-01-11")
        self.assertEqual(len(self.store.applications()), 1)
        self.assertEqual(self.store.applications()[0]["submitted_on"], DAY)

    def test_alias_chains_resolve_and_cycles_are_rejected(self):
        self.store.add_alias("platform:a", "platform:b")
        self.store.add_alias("platform:b", "platform:c")
        self.assertEqual(self.store.canonical("platform:a"), "platform:c")
        with self.assertRaises(UserError):
            self.store.add_alias("platform:c", "platform:a")
        self.store.add_application("platform:a", "applied", DAY)
        self.assertEqual(self.store.applications()[0]["key"], "platform:c")

    def test_confirmed_progress_without_submission_date_cannot_be_downgraded(self):
        self.store.add_application(job_example()["key"], "interview", DAY)
        self.assertIsNone(self.store.applications()[0]["submitted_on"])
        for status in ("pending", "not_applied"):
            with self.assertRaises(UserError):
                self.store.add_application(job_example()["key"], status, "2030-01-11")

    def test_delivery_reserved_before_io_is_at_most_once(self):
        key = "daily:2030-01-10"
        self.assertTrue(self.store.reserve_delivery(key, "fictional-destination", "message"))
        self.assertEqual(self.store.delivery(key)["state"], "inflight")
        self.assertFalse(self.store.reserve_delivery(key, "fictional-destination", "message"))
        self.assertFalse(self.store.reserve_delivery(key, "other-destination", "changed message"))
        self.store.finish_delivery(key, {"outcome": "unknown", "reason": "Timeout"})
        self.assertFalse(self.store.reserve_delivery(key, "fictional-destination", "message"))
        self.assertNotIn("fictional-destination", str(self.store.delivery(key)))
        self.assertTrue(self.store.acknowledge_not_sent(key))
        self.assertTrue(self.store.reserve_delivery(key, "fictional-destination", "message"))
        self.store.finish_delivery(key, {"outcome": "sent", "ts": "123.456"})
        with self.assertRaises(UserError):
            self.store.acknowledge_not_sent(key)

    def test_state_database_symlink_is_rejected(self):
        other = Path(self.temp.name) / "other"
        other.mkdir()
        (other / "state.sqlite3").symlink_to(self.store.directory / "state.sqlite3")
        with self.assertRaises(UserError):
            Store(other)


if __name__ == "__main__":
    unittest.main()
