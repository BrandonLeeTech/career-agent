import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from career_agent.http import RemoteError, _NoRedirect, request_json
from career_agent.sources import collect_source, plain_text


NOW = "2030-01-10T00:00:00+00:00"


def greenhouse_item(job_id=1):
    return {
        "id": job_id, "title": "Software Test Engineer", "internal_job_id": 4,
        "absolute_url": f"https://job-boards.greenhouse.io/fictional/jobs/{job_id}",
        "content": "&lt;p&gt;Python &amp; pytest&lt;/p&gt;&lt;script&gt;ignored&lt;/script&gt;",
        "location": {"name": "Remote APAC"}, "updated_at": "2030-01-09T10:00:00Z",
    }


def lever_item(job_id="job-1"):
    return {
        "id": job_id, "text": "Automation Engineer", "categories": {
            "location": "Taipei", "allLocations": ["Taipei", "Singapore"], "commitment": "Full-time",
        }, "hostedUrl": f"https://jobs.lever.co/fictional/{job_id}",
        "descriptionPlain": "Python API tests", "lists": [{"text": "Requirements", "content": "<li>SQL</li>"}],
        "additionalPlain": "English communication", "workplaceType": "remote",
        "salaryRange": {"currency": "USD", "interval": "per-year-salary", "min": 50000, "max": 75000},
    }


class CollectorsTest(unittest.TestCase):
    def test_greenhouse_uses_official_content_api(self):
        calls = []

        def fetch(url, **kwargs):
            calls.append((url, kwargs))
            return {"jobs": [greenhouse_item()], "meta": {"total": 1}}

        result = collect_source({"provider": "greenhouse", "board": "fictional", "company": "Fictional Inc"}, fetch_json=fetch, now=NOW)
        job = result["jobs"][0]
        self.assertTrue(result["complete"])
        self.assertEqual(calls[0][0], "https://boards-api.greenhouse.io/v1/boards/fictional/jobs?content=true")
        self.assertEqual(job["key"], "greenhouse:fictional:1")
        self.assertEqual(job["description"], "Python & pytest")
        self.assertEqual(job["workplace"], "unspecified")
        self.assertEqual(job["verified_at"], NOW)
        self.assertNotIn("taiwan_eligible", job)
        self.assertNotIn("guaranteed_salary", job)

    def test_greenhouse_total_mismatch_is_partial(self):
        result = collect_source({"provider": "greenhouse", "board": "fictional"}, fetch_json=lambda *_a, **_k: {"jobs": [greenhouse_item()], "meta": {"total": 3}}, now=NOW)
        self.assertFalse(result["complete"])
        self.assertEqual(result["jobs"][0]["status"], "open")

    def test_source_failure_never_means_closed(self):
        def fetch(*_args, **_kwargs):
            raise RemoteError("Remote service returned HTTP 404.", status=404)

        result = collect_source({"provider": "greenhouse", "board": "fictional"}, fetch_json=fetch, now=NOW)
        self.assertFalse(result["complete"])
        self.assertEqual(result["jobs"], [])
        self.assertNotIn("closed", result)

    def test_empty_complete_board_does_not_assert_closure(self):
        result = collect_source({"provider": "greenhouse", "board": "fictional"}, fetch_json=lambda *_a, **_k: {"jobs": [], "meta": {"total": 0}})
        self.assertTrue(result["complete"])
        self.assertNotIn("closed", result)

    def test_one_malformed_job_marks_collection_partial(self):
        result = collect_source({"provider": "greenhouse", "board": "fictional"}, fetch_json=lambda *_a, **_k: {"jobs": [greenhouse_item(), {"id": 2}], "meta": {"total": 2}})
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["jobs"]), 1)

    def test_lever_paginates_and_collects_requirement_lists(self):
        calls = []

        def fetch(url, **kwargs):
            calls.append(url)
            if "skip=0" in url:
                return [lever_item(f"id-{n}") for n in range(100)]
            return [lever_item("last")]

        result = collect_source({"provider": "lever", "board": "fictional", "region": "eu"}, fetch_json=fetch, now=NOW)
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["jobs"]), 101)
        self.assertIn("api.eu.lever.co", calls[0])
        self.assertIn("skip=100", calls[1])
        job = result["jobs"][0]
        self.assertIn("SQL", job["description"])
        self.assertEqual(job["location"], "Taipei; Singapore")
        self.assertEqual(job["workplace"], "remote")
        self.assertIsNone(job["source_updated_at"])
        self.assertEqual(job["salary_evidence"]["currency"], "USD")

    def test_lever_repeated_page_stops_as_partial(self):
        calls = []

        def fetch(url, **_kwargs):
            calls.append(url)
            return [lever_item(f"id-{n}") for n in range(100)]

        result = collect_source({"provider": "lever", "board": "fictional"}, fetch_json=fetch)
        self.assertFalse(result["complete"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result["jobs"]), 100)

    def test_ashby_hybrid_is_not_full_remote(self):
        item = {
            "title": "SDET", "location": "Taipei", "isRemote": True, "workplaceType": "Hybrid",
            "employmentType": "FullTime", "isListed": True,
            "secondaryLocations": [{"location": "Kaohsiung"}],
            "descriptionPlain": "pytest and CI", "publishedAt": "2030-01-01T00:00:00Z",
            "jobUrl": "https://jobs.ashbyhq.com/fictional/11111111-2222-3333-4444-555555555555",
        }
        data = {"apiVersion": "1", "jobs": [item, dict(item, isListed=False)]}
        result = collect_source({"provider": "ashby", "board": "fictional"}, fetch_json=lambda *_a, **_k: data, now=NOW)
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["jobs"]), 1)
        job = result["jobs"][0]
        self.assertEqual(job["workplace"], "hybrid")
        self.assertIsNone(job["source_updated_at"])
        self.assertEqual(job["source_published_at"], item["publishedAt"])
        self.assertTrue(job["key"].endswith("11111111-2222-3333-4444-555555555555"))

    def test_invalid_slug_does_not_make_network_request(self):
        def forbidden(*args, **kwargs):
            self.fail("Network must not be called")

        for board in ("../../secret", "https://evil.invalid", "x?key=secret", "../a", "a/b"):
            result = collect_source({"provider": "lever", "board": board}, fetch_json=forbidden)
            self.assertFalse(result["complete"])
            self.assertTrue(result["errors"])

    def test_script_in_job_url_is_rejected(self):
        item = greenhouse_item()
        item["absolute_url"] = "javascript:alert(1)"
        result = collect_source({"provider": "greenhouse", "board": "fictional"}, fetch_json=lambda *_a, **_k: {"jobs": [item]})
        self.assertFalse(result["complete"])
        self.assertEqual(result["jobs"], [])


class Response(io.BytesIO):
    status = 200


class TransportTest(unittest.TestCase):
    def test_url_allowlist_and_https_fail_before_dns(self):
        with patch("career_agent.http.socket.getaddrinfo") as dns:
            for url in ("http://api.lever.co/v0", "https://api.lever.co.evil.invalid/", "https://127.0.0.1/", "https://x:secret@api.lever.co/", "https://api.lever.co:123/"):
                with self.assertRaises(RemoteError):
                    request_json(url, allowed_hosts={"api.lever.co"})
            dns.assert_not_called()

    def test_private_dns_fails_before_request(self):
        with patch("career_agent.http.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]), patch("career_agent.http.build_opener") as opener:
            with self.assertRaisesRegex(RemoteError, "non-public"):
                request_json("https://api.lever.co/")
            opener.assert_not_called()

    def test_redirects_are_not_followed(self):
        with self.assertRaisesRegex(RemoteError, "Redirect rejected"):
            _NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.invalid/?secret=x")

    def test_error_body_and_url_secret_never_appear(self):
        error = HTTPError("https://hooks.slack.com/services/SECRET", 429, "SECRET", {}, io.BytesIO(b"SECRET"))
        with patch("career_agent.http._check_public_dns"), patch("career_agent.http.build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaises(RemoteError) as raised:
                request_json("https://hooks.slack.com/services/SECRET", method="POST", payload={"text": "test"})
            self.assertEqual(raised.exception.status, 429)
            self.assertNotIn("SECRET", str(raised.exception))
            self.assertEqual(opener.return_value.open.call_count, 1)

    def test_size_cap_and_invalid_json_are_safe_failures(self):
        with patch("career_agent.http._check_public_dns"), patch("career_agent.http.build_opener") as opener, patch("career_agent.http.MAX_RESPONSE_BYTES", 16):
            opener.return_value.open.return_value = Response(b"x" * 17)
            with self.assertRaisesRegex(RemoteError, "size limit"):
                request_json("https://api.lever.co/")
            opener.return_value.open.return_value = Response(b"<html>oops")
            with self.assertRaisesRegex(RemoteError, "valid JSON"):
                request_json("https://api.lever.co/")

    def test_valid_json_response(self):
        with patch("career_agent.http._check_public_dns"), patch("career_agent.http.build_opener") as opener:
            opener.return_value.open.return_value = Response(json.dumps({"jobs": []}).encode())
            self.assertEqual(request_json("https://api.lever.co/"), {"jobs": []})


if __name__ == "__main__":
    unittest.main()
