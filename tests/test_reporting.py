"""Malformed input and report integrity regressions (synthetic data only)."""

import copy
import unittest

from career_agent.config import UserError
from career_agent.evidence import review_template, validate_reviews
from career_agent.reporting import escape, job_table, link
from career_agent.state import content_hash


def example_job():
    job = {
        "key": "greenhouse:fictional:sample_id", "company": "Fictional Labs",
        "title": "SDET", "url": "https://example.test/jobs/sample_id",
        "description": "Synthetic JD", "location": "Taipei", "workplace": "onsite",
        "verified_at": "2030-01-02T00:00:00Z", "status": "open",
    }
    job["content_hash"] = content_hash(job)
    return job


class ReviewShapeTests(unittest.TestCase):
    def check_invalid(self, mutate):
        job = example_job()
        review = review_template(job)
        mutate(review)
        with self.assertRaises(UserError) as error:
            validate_reviews({"schema_version": 1, "jobs": [review]}, [job])
        # User-visible errors should not echo submitted private data.
        self.assertNotIn("PRIVATE CONTENT", str(error.exception))

    def test_blank_template_is_valid_but_not_claimed_complete(self):
        job = example_job()
        review = review_template(job)
        validated = validate_reviews({"schema_version": 1, "jobs": [review]}, [job])
        self.assertEqual(validated, [review])

    def test_unhashable_job_key_is_controlled_error(self):
        for value in ([], {}, None, 5):
            self.check_invalid(lambda r: r.update(key=value))

    def test_metadata_must_be_a_flat_object(self):
        for value in (None, [], "PRIVATE CONTENT", {"unexpected": ["PRIVATE CONTENT"]}, {"x": float("nan")}):
            self.check_invalid(lambda r: r.update(metadata=value))

    def test_all_fact_cells_are_checked(self):
        for value in (None, [], "PRIVATE CONTENT"):
            self.check_invalid(lambda r: r["facts"].update(headcount=value))
            self.check_invalid(lambda r: r["facts"].update(unrecognized=value))
        self.check_invalid(lambda r: r["facts"]["headcount"].update(value={"PRIVATE CONTENT": 3}))
        self.check_invalid(lambda r: r["facts"]["headcount_scope"].update(value=[]))

    def test_source_and_date_shapes_are_checked(self):
        for value in ([], {}, 123, "http://example.test/source", "https://user:password@example.test"):
            self.check_invalid(lambda r: r["scores"]["technical"].update(source_url=value))
        for value in ([], {}, 123, "2030/01/02", "2030-99-99"):
            self.check_invalid(lambda r: r["scores"]["technical"].update(checked_on=value))
        self.check_invalid(lambda r: r["scores"]["technical"].update(note={"PRIVATE CONTENT": 3}))

    def test_salary_fields_do_not_accept_nested_objects(self):
        for field in ("annual_guaranteed_min", "monthly_base_min", "guaranteed_months", "guaranteed_bonus", "fx_to_target", "currency", "market_estimate"):
            self.check_invalid(lambda r: r["salary"].update({field: {"PRIVATE CONTENT": 1}}))
        self.check_invalid(lambda r: r["salary"].update(fx_checked_on=[]))

    def test_duplicate_and_invalid_batch_do_not_mutate_inputs(self):
        job = example_job()
        first = review_template(job)
        invalid = copy.deepcopy(first)
        invalid["metadata"] = None
        before = copy.deepcopy(first)
        with self.assertRaises(UserError):
            validate_reviews({"schema_version": 1, "jobs": [first, invalid]}, [job])
        self.assertEqual(first, before)


class MarkdownIntegrityTests(unittest.TestCase):
    def test_backslash_is_escaped_before_link_bracket(self):
        # Two escapes for the supplied backslash, one for the literal bracket.
        self.assertEqual(escape("x\\](https://example.test/spoof)"), "x" + "\\" * 3 + "](https://example.test/spoof)")
        result = link("x\\](https://example.test/spoof)", "https://example.test/real")
        self.assertTrue(result.startswith("[x" + "\\" * 3 + "]"))
        self.assertTrue(result.endswith("](https://example.test/real)"))

    def test_unsafe_html_and_control_characters_are_not_reproduced(self):
        rendered = escape("<script>\x1b\x00\x7f[secret]\n|*")
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("\x1b", rendered)
        self.assertNotIn("\x00", rendered)
        self.assertNotIn("\x7f", rendered)
        self.assertNotIn("\n", rendered)
        self.assertIn("\\[secret\\]", rendered)
        self.assertIn("\\|\\*", rendered)

    def test_url_delimiters_cannot_break_table_or_link(self):
        result = link("test", "https://example.test/a|b/[x]/c\\d/(e)?x=a b&y=2")
        self.assertEqual(result, "[test](https://example.test/a%7Cb/%5Bx%5D/c%5Cd/%28e%29?x=a%20b&y=2)")

    def test_non_https_or_credential_link_is_not_clickable(self):
        for url in ("javascript:alert(1)", "http://example.test", "https://user:pass@example.test/secret"):
            rendered = link("Example", url)
            self.assertNotIn("](", rendered)

    def test_pending_rows_include_reusable_job_key(self):
        row = {"job": example_job(), "assessment": {"score": None}, "application_status": "unknown", "next_action": "Review evidence"}
        table = job_table([row])
        self.assertIn("職缺 ID", table)
        self.assertIn("greenhouse:fictional:sample\\_id", table)
        self.assertIn("【待確認】", table)
        self.assertNotIn("【未投遞】", table)


if __name__ == "__main__":
    unittest.main()
