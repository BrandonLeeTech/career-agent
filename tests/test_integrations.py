"""Contract and privacy tests; no external service receives test data."""

import copy
import json
import os
import unittest
from unittest.mock import patch

from career_agent.http import RemoteError
from career_agent.intelligence import analyze_job, candidate_payload
from career_agent.notifications import render_slack_summary, send_slack


def completed_output(value):
    return {
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}],
    }


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.job = {"title": "Automation Engineer", "description": "Python, pytest and Docker. SQL is a plus."}
        self.profile = {
            "name": "Synthetic Private Person", "email": "private@example.test",
            "salary": 123456, "employer": "PRIVATE EMPLOYER", "applications": ["PRIVATE APPLICATION"],
            "skills": ["Python", "pytest", "private@example.test", "https://example.test/private", "Real Name"],
            "years_experience": 4,
            "resume": "PRIVATE RESUME", "profile_url": "https://example.test/profile",
        }
        self.valid = {"summary": "Prepare API testing examples.", "matched_skills": ["Python"], "gaps": ["SQL mention needs review."], "questions": []}

    def test_mock_does_not_use_network_or_mutate_inputs(self):
        original = copy.deepcopy((self.job, self.profile))
        result = analyze_job(self.job, self.profile, request=lambda *a, **kw: self.fail("Network used by mock"))
        self.assertEqual(result["provider"], "mock")
        self.assertEqual(result["matched_skills"], ["Python", "pytest"])
        self.assertTrue(result["advisory_only"])
        self.assertEqual(original, (self.job, self.profile))
        self.assertNotIn("score", result)
        self.assertNotIn("open", result)

    def test_remote_must_be_explicit(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", request=lambda *a, **kw: self.fail("Remote opt-in bypassed"))
        self.assertEqual(result["reason"], "remote_analysis_not_allowed")

    def test_remote_payload_excludes_all_private_fields(self):
        captured = {}

        def fake(url, **kwargs):
            captured.update(kwargs)
            self.assertEqual(url, "https://api.openai.com/v1/responses")
            return completed_output(self.valid)

        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=fake)
        self.assertEqual(result["status"], "ok")
        sent = captured["payload"]
        self.assertFalse(sent["store"])
        self.assertTrue(sent["text"]["format"]["strict"])
        decoded = json.loads(sent["input"][0]["content"])
        self.assertEqual(decoded["candidate"], {"skills": ["Python", "pytest"], "years_experience": 4})
        serialized = json.dumps(sent)
        for value in ("Private Person", "private@example.test", "PRIVATE EMPLOYER", "123456", "PRIVATE APPLICATION", "PRIVATE RESUME", "Real Name", "/profile", "test-key-not-real"):
            self.assertNotIn(value, serialized)
        self.assertNotIn("tools", sent)

    def test_model_cannot_add_facts_or_scores(self):
        invalid = {**self.valid, "score": 99, "taiwan_eligible": True}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=lambda *a, **k: completed_output(invalid))
        self.assertEqual(result["reason"], "invalid_analysis_output")

    def test_invented_candidate_skill_rejected(self):
        invalid = {**self.valid, "matched_skills": ["Kubernetes"]}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=lambda *a, **k: completed_output(invalid))
        self.assertEqual(result["reason"], "invalid_analysis_output")

    def test_invalid_years_and_free_text_skill_are_omitted(self):
        for years in ("secret", float("nan"), float("inf"), True, -1, 100):
            value = candidate_payload({"skills": ["private@example.test", "Python"], "years_experience": years})
            self.assertIsNone(value["years_experience"])
            self.assertEqual(value["skills"], ["Python"])

    def test_missing_model_and_key_do_not_contact_service(self):
        no_call = lambda *a, **kw: self.fail("Unexpected request")
        with patch.dict(os.environ, {}, clear=True):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=no_call)
            self.assertEqual(result["reason"], "missing_or_invalid_api_key")
            result = analyze_job(self.job, self.profile, provider="openai", allow_remote=True, request=no_call)
            self.assertEqual(result["reason"], "explicit_model_required")

    def test_remote_errors_do_not_leak_response_or_secret(self):
        def fake(*args, **kwargs):
            raise RuntimeError("PRIVATE ERROR BODY and Bearer test-key-not-real")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=fake)
        self.assertEqual(result["reason"], "remote_request_failed")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertNotIn("test-key", json.dumps(result))

    def test_incomplete_refusal_invalid_json_are_distinct(self):
        cases = [
            ({"status": "incomplete", "output": []}, "incomplete_or_invalid_response"),
            ({"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "PRIVATE refusal"}]}]}, "model_refused"),
            ({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "not JSON PRIVATE"}]}]}, "invalid_analysis_output"),
        ]
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            for response, reason in cases:
                result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=lambda *a, **k: response)
                self.assertEqual(result["reason"], reason)
                self.assertNotIn("PRIVATE", json.dumps(result))

    def test_malformed_content_and_oversized_analysis_fail_closed(self):
        responses = [
            {"status": "completed", "output": None},
            {"status": "completed", "output": [{"type": "message", "content": None}]},
            {"status": "completed", "output": [{"type": "message", "content": [None]}]},
            completed_output({**self.valid, "summary": "x" * 1001}),
            completed_output({**self.valid, "gaps": ["gap"] * 9}),
            completed_output({**self.valid, "questions": [None]}),
        ]
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key-not-real"}):
            for response in responses:
                result = analyze_job(self.job, self.profile, provider="openai", model="example-model", allow_remote=True, request=lambda *a, **k: response)
                self.assertEqual(result["reason"], "invalid_analysis_output")


class SlackTests(unittest.TestCase):
    def test_allowlist_summary_omits_profile_receipts_and_salary(self):
        snapshot = {
            "date": "2030-01-02", "profile": {"email": "private@example.test", "salary": "PRIVATE SALARY"},
            "selected": [{
                "job": {"company": "Fictional Labs", "title": "SDET", "location": "Taiwan", "workplace": "remote", "url": "https://jobs.lever.co/fictional/sample-id?token=secret#secret", "salary": "PRIVATE SALARY"},
                "application_status": "unknown", "next_action": "PRIVATE NOTE",
            }],
            "pending": [], "applications": [{"receipt": "https://mail.google.com/secret"}],
            "verified_report_url": "https://mail.google.com/secret",
        }
        text = render_slack_summary(snapshot)
        self.assertIn("【待確認】", text)
        self.assertIn("https://jobs.lever.co/fictional/sample-id", text)
        for private in ("PRIVATE", "private@example.test", "secret", "mail.google.com"):
            self.assertNotIn(private, text)
        self.assertLessEqual(len(text), 2500)

    def test_summary_limits_rows_without_partial_links(self):
        row = {"job": {"company": "Fictional " * 30, "title": "SDET " * 80, "location": "Remote", "workplace": "remote", "url": "https://example.test/" + "path" * 50}, "application_status": "applied"}
        text = render_slack_summary({"date": "2030-01-02", "selected": [row] * 30, "pending": []})
        self.assertLessEqual(len(text), 2500)
        self.assertLessEqual(text.count("•"), 5)
        self.assertIn("正選 30 筆", text)

    def test_private_links_and_hook_secret_paths_not_rendered_as_jobs(self):
        private_urls = [
            "https://user:password@example.test/secret",
            "https://hooks.slack.com/services/secret",
            "https://example.slack.com/archives/secret",
            "https://mail.google.com/mail/u/0/secret",
            "https://chatgpt.com/space/secret",
            "https://127.0.0.1/secret",
            "https://[::1]/secret",
            "https://localhost/secret",
        ]
        for url in private_urls:
            snapshot = {"date": "2030-01-02", "selected": [{"job": {"company": "Example", "title": "SDET", "url": url}}]}
            text = render_slack_summary(snapshot)
            self.assertNotIn("secret", text)

    def test_requires_explicit_target_and_key(self):
        no_call = lambda *a, **kw: self.fail("Unexpected request")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(send_slack("Hello", request=no_call)["reason"], "explicit_channel_id_required")
            self.assertEqual(send_slack("Hello", channel="CEXAMPLE123", request=no_call)["reason"], "missing_or_invalid_slack_token")

    def test_send_plain_text_no_unfurl_and_keep_only_receipt(self):
        captured = {}
        def fake(url, **kwargs):
            captured.update(kwargs)
            self.assertEqual(url, "https://slack.com/api/chat.postMessage")
            return {"ok": True, "channel": "CEXAMPLE123", "ts": "1234567890.123456", "message": {"text": "PRIVATE CONTENT"}}
        result = send_slack("<!channel> Example", channel="CEXAMPLE123", token="not-a-real-token", request=fake)
        self.assertEqual(result, {"outcome": "sent", "ts": "1234567890.123456"})
        payload = captured["payload"]
        self.assertFalse(payload["mrkdwn"])
        self.assertFalse(payload["unfurl_links"])
        self.assertFalse(payload["unfurl_media"])
        self.assertEqual(payload["blocks"][0]["text"]["type"], "plain_text")

    def test_timeout_and_5xx_are_unknown_with_single_attempt(self):
        for error in (TimeoutError("PRIVATE"), RemoteError("PRIVATE", status=500), RuntimeError("PRIVATE")):
            calls = []
            def fake(*a, **kw):
                calls.append(True)
                raise error
            result = send_slack("Example", channel="CEXAMPLE123", token="not-a-real-token", request=fake)
            self.assertEqual(result["outcome"], "unknown")
            self.assertEqual(len(calls), 1)
            self.assertNotIn("PRIVATE", json.dumps(result))

    def test_known_rejections_are_failed_not_unknown(self):
        result = send_slack("Example", channel="CEXAMPLE123", token="not-a-real-token", request=lambda *a, **kw: {"ok": False, "error": "invalid_auth"})
        self.assertEqual(result, {"outcome": "failed", "reason": "invalid_auth"})
        def rate_limited(*a, **kw):
            raise RemoteError("secret", status=429)
        result = send_slack("Example", channel="CEXAMPLE123", token="not-a-real-token", request=rate_limited)
        self.assertEqual(result, {"outcome": "failed", "reason": "rate_limited"})

    def test_server_error_and_malformed_receipt_never_claim_sent(self):
        cases = [
            {"ok": False, "error": "internal_error"},
            {"ok": False, "error": "PRIVATE AUTH BODY"},
            {"ok": True},
            {"ok": True, "ts": "123.456", "channel": "COTHER123"},
            {"ok": True, "ts": "PRIVATE"},
            [],
        ]
        for response in cases:
            result = send_slack("Example", channel="CEXAMPLE123", token="not-a-real-token", request=lambda *a, **kw: response)
            self.assertEqual(result["outcome"], "unknown")
            self.assertNotIn("PRIVATE", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
