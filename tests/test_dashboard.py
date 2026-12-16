"""Exercise real Streamlit widgets in an isolated synthetic home."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None
from career_agent.ui_data import live_data


@unittest.skipUnless(AppTest, "optional UI")
class Dashboard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        env = patch.dict(
            os.environ,
            CAREER_AGENT_UI_HOME=tmp.name,
            CAREER_AGENT_UI_PASSWORD="",
            CAREER_AGENT_UI_PROFILE="sample",
            CAREER_AGENT_UI_DEMO="0",
        )
        env.start()
        self.addCleanup(env.stop)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "career_agent/ui_app.py"),
            default_timeout=10,
        ).run()

    def check(self):
        self.assertFalse(list(self.app.exception) + list(self.app.error))

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.check()

    def nav(self, label):
        self.app.radio(key="nav").set_value(label).run()
        self.check()

    def test_home_resume_and_delete(self):
        a = self.app
        a.text_input[0].input("Designer")
        self.click("建立本機資料")
        self.click("讓 AI 更了解我")
        self.click("暫停")
        self.click("繼續追問")
        self.click("略過 30 天")
        self.nav("資料管理")
        import secrets
        phrase = secrets.token_hex(16)
        a.text_input[0].input(phrase)
        a.text_input[1].input(phrase)
        self.click("準備本機匯出")
        self.assertEqual(len(a.get("download_button")), 1)
        a.text_input[-1].input("DELETE sample").run()
        self.click("永久刪除此個人資料")
        self.assertFalse((Path(self.root) / "sample" / "state.sqlite3").exists())

    def test_access_gate(self):
        import secrets
        phrase = secrets.token_hex(18)
        with patch.dict(os.environ, CAREER_AGENT_UI_PASSWORD=phrase):
            self.app.run()
            self.assertEqual(len(self.app.text_input), 1)
            self.app.text_input[0].input(phrase)
            self.click("解鎖")
            self.assertGreater(len(self.app.text_input), 1)
            self.click("鎖定")
            self.assertEqual(len(self.app.text_input), 1)

    def test_journey(self):
        a = self.app
        a.text_input[0].input("Designer")
        self.click("建立本機資料")
        self.nav("職缺瀏覽")
        for field, value in zip(
            a.text_input, ["Example", "Designer", "https://example.test/job", "Remote"]
        ):
            field.input(value)
        a.text_area[0].input("Figma")
        self.click("保存職缺")
        a.text_input[5].input("sample")
        a.text_input[6].input("Example")
        self.click("加入來源")
        self.assertEqual(
            live_data("sample", self.root)["config"]["sources"][0]["region"], "global"
        )
        self.nav("職涯追問")
        self.click("讓 AI 更了解我")
        next(x for x in a.text_area if x.label == "你的回答").input(
            "Designed a prototype using Figma"
        ).run()
        self.click("整理為草稿")
        self.assertFalse(live_data("sample", self.root)["config"]["profile"]["skills"])
        self.click("確認寫入個人資料")
        self.assertEqual(
            live_data("sample", self.root)["jobs"][0]["match"]["matched"], ["Figma"]
        )
        for page in [
            "今日重點",
            "個人資料",
            "職缺分析",
            "面試準備",
            "趨勢",
            "資料管理",
            "AI 助理",
            "投遞管理",
        ]:
            self.nav(page)
        a.selectbox[1].select("interview")
        self.click("只更新本機紀錄")
        self.nav("職缺分析")
        for field in a.selectbox[2:]:
            if "Yes" in field.options:
                field.select("Yes")
        a.text_area[0].input("Sample evidence")
        a.checkbox[0].check()
        self.click("取代本次審核")
        self.assertEqual(
            live_data("sample", self.root)["jobs"][0]["assessment"]["disposition"],
            "selected",
        )
        self.nav("面試準備")
        self.nav("AI 助理")
        a.radio[0].set_value("Connected").run()
        self.check()
        self.nav("趨勢")
        self.click("保存今天排名，當日只保留首次結果")
        self.assertEqual(len(live_data("sample", self.root)["snapshots"]), 1)
