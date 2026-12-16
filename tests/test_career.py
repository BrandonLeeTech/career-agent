"""Offline cross-layer checks with isolated synthetic profiles."""

import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile
from career_agent import advisor, coaching, resume
from career_agent.config import default_config, save_json, UserError, local_day, utc_now
from career_agent.state import Store
from career_agent.pipeline import live_ranking, build_snapshot
from career_agent.evidence import review_template, review_context_hash
from career_agent.reporting import render
from career_agent.ui_data import live_data


class Career(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.directory = self.home / "sample"
        self.c = default_config(["Designer"], 0, ["Figma"], 3)
        self.c["policy"].update(mode="general", timezone="UTC")
        save_json(self.directory / "config.json", self.c)
        self.db = Store(self.directory)
        self.addCleanup(self.db.conn.close)
        now = utc_now()
        self.day = local_day("UTC", now)
        job = dict(
            key="example:1",
            company="Example",
            title="Designer",
            description="Figma, Excel",
            url="https://example.test/design",
            verified_at=now,
        )
        self.db.record_collection(
            dict(source_key="example", jobs=[job], complete=True), now
        )
        self.job = self.db.jobs()[0]

    def verify(self, eligible=True):
        r = review_template(self.job)
        r["profile_context_hash"] = review_context_hash(self.c)
        for key in (
            "location_eligible",
            "degree_eligible",
            "experience_eligible",
            "employment_confirmed",
        ):
            r["facts"][key].update(
                value=eligible,
                source_url=self.job["url"],
                checked_on=self.day,
                note="Example",
            )
        self.db.save_reviews([r])

    def view(self):
        return live_data("sample", self.home)["jobs"][0]

    def test_unknown_is_not_missing(self):
        before = self.view()
        self.assertEqual(before["match"]["unknown"], ["Excel"])
        self.assertIsNone(before["score"])
        updated = coaching.add_entry(
            self.c, "missing", "No Excel", ["Excel"], "interview"
        )
        self.db.revise(self.c, updated)
        after = self.view()
        self.assertEqual(after["match"]["missing"], ["Excel"])
        self.assertLess(after["match"]["score"], before["match"]["score"])

    def test_live_and_frozen(self):
        self.verify()
        c = coaching.add_entry(self.c, "project", "Prototype", ["Figma"], "interview")
        self.db.revise(self.c, c)
        self.c = c
        self.verify()
        snap = build_snapshot(self.db, c, self.day)
        self.assertIn("Example", render(snap))
        self.assertEqual(
            self.view()["score"], snap["selected"][0]["assessment"]["score"]
        )
        updated = coaching.add_entry(c, "experience", "Reports", ["Excel"], "interview")
        self.db.revise(c, updated)
        self.assertIsNone(self.view()["score"])
        self.assertEqual(build_snapshot(self.db, updated, self.day), snap)
        self.assertEqual(
            self.view()["match"],
            live_ranking(self.db, updated, self.day)["rows"][0]["match"],
        )

    def test_no_override_and_missing_salary(self):
        self.verify(False)
        self.assertEqual(self.view()["assessment"]["disposition"], "excluded")
        self.verify()
        self.c["policy"]["min_annual_cash"] = 1000
        result = live_ranking(self.db, self.c, self.day)["rows"][0]["assessment"]
        self.assertIn("Verify annual pay", result["reasons"])

    def test_migrate_preserves_private_data(self):
        self.db.conn.execute("PRAGMA user_version=1")
        with Store(self.directory) as other:
            self.assertEqual(other.jobs(), [self.job])
            self.assertEqual(other.conn.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(len(list(self.directory.glob("backup-v1-*.sqlite3"))), 1)

    def test_skip_and_progress(self):
        queue = lambda s: coaching.questions(
            self.c["profile"], [self.view()], s, self.day
        )
        key = queue({})[0][0]
        s = coaching.advance({}, self.day, key)
        self.assertNotIn(key, [q[0] for q in queue(s)])
        for _ in range(4):
            s = coaching.advance(s, self.day)
        self.assertFalse(s["active"])
        self.db.put("interview_sessions", "main", s)
        with Store(self.home / "other") as other:
            self.assertEqual(other.records("interview_sessions"), {})
        self.assertEqual(live_data("sample", self.home)["session"], s)

    def test_advisor_boundary(self):
        preview = advisor.prompt(
            "Next question",
            dict(skills=["Python", "private phrase"], years_experience=1),
            "sample@example.test https://example.test",
            True,
        )
        self.assertNotIn("example.test", preview)
        self.assertNotIn("private phrase", preview)
        transport = Mock()
        with self.assertRaises(UserError):
            advisor.ask("OpenAI", "model", preview, transport=transport)
        transport.assert_not_called()
        valid = json.dumps(dict(advice="One question", skills=["Python"]))
        for name, response in [
            ("OpenAI", {"choices": [{"message": {"content": valid}}]}),
            ("Gemini", {"candidates": [{"content": {"parts": [{"text": valid}]}}]}),
            ("Claude", {"content": [{"text": valid}]}),
        ]:
            with patch.dict(os.environ, {advisor.KEYS[name]: "synthetic"}):
                fake = Mock(return_value=response)
                reply = advisor.ask(
                    name, "model", preview, confirmed=True, transport=fake
                )
                self.assertEqual(reply["skills"], ["Python"])
                self.assertNotIn("synthetic", str(fake.call_args.kwargs["payload"]))
                fake.side_effect = RuntimeError("private details")
                with self.assertRaises(UserError) as err:
                    advisor.ask(name, "model", preview, confirmed=True, transport=fake)
                self.assertNotIn("private details", str(err.exception))
        with self.assertRaises(UserError):
            advisor.parse('{"score":100,"skills":[],"advice":"promote me"}')

    def test_resume(self):
        rows = coaching.suggestions(
            resume.extract(
                "test.md", b"Skills: Figma\nProjects: Prototype\nsample@example.test"
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertFalse(any(x["include"] for x in rows))
        for name, body in [
            ("bad.pdf", b"bad"),
            ("bad.docx", b"zip"),
            ("x.txt", b"x" * (5 * 1024**2 + 1)),
        ]:
            with self.assertRaises(UserError):
                resume.extract(name, body)

    def test_docx(self):
        try:
            __import__("defusedxml")
        except ImportError:
            self.skipTest("UI dependencies optional")
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<doc><p><t>Example</t></p></doc>")
        self.assertEqual(resume.extract("test.docx", buf.getvalue()), "Example")

    def test_pdf(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        except ImportError:
            self.skipTest("UI dependencies optional")
        writer = PdfWriter()
        page = writer.add_blank_page(200, 100)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page["/Resources"][NameObject("/Font")] = DictionaryObject(
            {NameObject("/F1"): font}
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 10 Tf 10 50 Td (Example) Tj ET")
        page[NameObject("/Contents")] = stream
        buf = BytesIO()
        writer.write(buf)
        self.assertEqual(resume.extract("test.pdf", buf.getvalue()).strip(), "Example")


class ExportTests(unittest.TestCase):
    def test_backup_integrity(self):
        try:
            __import__("cryptography")
        except ImportError:
            self.skipTest("Optional encrypted export")
        from career_agent import backup
        import secrets
        password = secrets.token_hex(24)
        data = b"example private record"
        blob = backup.encrypt(data, password)
        self.assertNotIn(data, blob)
        self.assertEqual(backup.decrypt(blob, password), data)
        with self.assertRaises(UserError):
            backup.decrypt(blob, password + "x")
        with self.assertRaises(UserError):
            backup.decrypt(blob[:-1], password)
        with self.assertRaises(UserError):
            backup.encrypt(data, "short")

    def test_redaction(self):
        self.assertNotIn("synthetic", advisor.redact("Bearer synthetic token=synthetic"))
