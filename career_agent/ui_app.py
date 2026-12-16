"""Optional Streamlit UI entry point. Local, explicit actions only."""

from __future__ import annotations

import argparse
import hmac
from career_agent.backup import encrypt
import os
import sys
import json
from collections import Counter
import streamlit as st

from career_agent.ui_data import demo_data, live_data
from career_agent import ui_profile, ui_jobs
from career_agent.config import (
    UserError,
    profile_directory,
    profile_lock,
    default_config,
    validate_config,
    save_json,
    local_day,
    load_config,
)
from career_agent.matching import split
from career_agent.state import Store
from career_agent.pipeline import build_snapshot


def _args() -> argparse.Namespace:
    forwarded = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--demo", action="store_true", default=os.getenv("CAREER_AGENT_UI_DEMO") == "1"
    )
    parser.add_argument(
        "--profile", default=os.getenv("CAREER_AGENT_UI_PROFILE", "default")
    )
    parser.add_argument("--home", default=os.getenv("CAREER_AGENT_UI_HOME"))
    return parser.parse_args(forwarded)


class Context:
    def __init__(self, args, zh):
        self.zh = zh
        self.directory = profile_directory(args.profile, args.home)
        self.data = live_data(args.profile, args.home)
        self.config = self.data["config"]
        self.day = local_day(self.config["policy"]["timezone"])

    def t(self, cn, en):
        return cn if self.zh else en

    def write(self, action):
        with profile_lock(self.directory), Store(self.directory) as db:
            if db.effective(load_config(self.directory)) != self.config:
                raise UserError("Profile changed. Refresh before saving.")
            action(db)
        st.session_state.saved = True
        st.rerun()


def analytics(ctx):
    d, t = ctx.data, ctx.t
    if st.button(
        t("保存今天排名，當日只保留首次結果", "Freeze first ranking of the day")
    ):
        ctx.write(lambda db: build_snapshot(db, ctx.config, ctx.day))
    if d["snapshots"]:
        import pandas as pd

        st.line_chart(pd.DataFrame(d["snapshots"]).set_index("date").sort_index())
    st.subheader(t("投遞進度", "Current stages"))
    if (ctx.directory / "state.sqlite3").exists():
        with Store.reader(ctx.directory) as db:
            events = [
                json.loads(r[0])
                for r in db.conn.execute("SELECT data FROM application_events")
            ]
        sent = {
            a["key"]
            for a in events
            if a.get("submitted_on") or a["status"] in ("applied", "interview", "offer")
        }
        interviews = {a["key"] for a in events if a["status"] == "interview"}
        offers = {a["key"] for a in events if a["status"] == "offer"}
        if sent:
            st.text(
                t("已投遞／曾面試／獲邀約", "Submitted / interviewed / offers")
                + f" · {len(sent)} / {len(interviews)} / {len(offers)}"
            )
            st.metric(
                t("面試轉換率", "Interview rate"), f"{len(interviews) / len(sent):.1%}"
            )
    st.json(dict(Counter(a["status"] for a in d["applications"])))
    st.subheader(t("常見待確認技能", "Frequent unconfirmed skills"))
    st.json(
        dict(
            Counter(
                x for j in d["jobs"] for x in j["match"].get("unknown", [])
            ).most_common(12)
        )
    )
    feedback = Counter(d["feedback"].values())
    st.json(dict(feedback))
    if feedback["salary"] >= 2:
        st.info(
            t(
                "多次回報薪資不符，可到個人資料調高年薪門檻或薪資權重。",
                "Consider raising your salary floor or pay weight under Profile.",
            )
        )


def settings(ctx):
    t, d = ctx.t, ctx.data
    st.caption(
        t(
            "資料保存在本機，SQLite 未加密。請保護下載檔。",
            "Local SQLite is not encrypted. Protect downloaded copies.",
        )
    )
    st.text(str(ctx.directory))
    st.warning(t("備份含所有歷史版本與私人筆記。請將密碼另存，遺失無法復原。", "Backups include revision history and private notes. Keep the passphrase separately. It cannot be recovered."))
    with st.form("private-export", clear_on_submit=True):
        password = st.text_input(t("匯出密碼（至少 14 字元）", "Export passphrase (14+ characters)"), type="password")
        confirm = st.text_input(t("確認密碼", "Confirm passphrase"), type="password")
        prepare = st.form_submit_button(t("準備本機匯出", "Prepare export"))
    if prepare:
        if password != confirm or len(password.strip()) < 14:
            raise UserError("Use matching passphrases of at least 14 characters.")
        with profile_lock(ctx.directory), Store(ctx.directory) as db:
            export = {"settings": ctx.config, "database": list(db.conn.iterdump())}
        st.download_button(
            t("下載私人資料", "Download private data"),
            encrypt(json.dumps(export, ensure_ascii=False).encode(), password),
            "profile.career-backup",
        )
    backups = list(ctx.directory.glob("backup-v1-*.sqlite3"))
    st.text(t("升級備份", "Migration backups") + f" · {len(backups)}")
    st.warning(
        t(
            "刪除會移除本機設定、歷史版本、資料庫、快取、升級備份與每日報告。外部匯出檔請另外處理。",
            "Deletion removes local config, history, database, cache, migration backups and daily reports. External copies remain.",
        )
    )
    phrase = "DELETE " + d["profile"]
    if st.text_input(t("輸入", "Type") + " " + phrase) == phrase and st.button(
        t("永久刪除此個人資料", "Delete profile permanently")
    ):
        with profile_lock(ctx.directory):
            paths = backups + [
                ctx.directory / n
                for n in (
                    "state.sqlite3",
                    "state.sqlite3-wal",
                    "state.sqlite3-shm",
                    "state.sqlite3-journal",
                )
            ]
            for folder, patterns in [
                ("reports", ["????-??-??.md", "????-??-??.json"]),
                ("logs", ["schedule.log", "schedule.err"]),
            ]:
                root = ctx.directory / folder
                if not root.is_symlink():
                    for pattern in patterns:
                        paths.extend(root.glob(pattern))
            for p in paths + [ctx.directory / "config.json"]:
                p.unlink(missing_ok=True)
        st.session_state.clear()
        st.rerun()


def render():
    args = _args()
    st.set_page_config(page_title="Career Agent", page_icon="🧭", layout="wide")
    st.sidebar.title("Career Agent")
    zh = st.sidebar.selectbox("Language", ["繁體中文", "English"]) == "繁體中文"

    def t(a, b):
        return a if zh else b

    if args.demo:
        d = demo_data()
        st.title("Career Agent · Demo")
        st.info(d["notice"])
        page = st.sidebar.radio(
            t("功能", "Pages"),
            ["Overview", "Job explorer", "Applications", "Analytics", "Settings"],
        )
        if page == "Overview":
            st.metric(t("追蹤職缺", "Tracked jobs"), len(d["jobs"]))
            st.dataframe(d["jobs"], hide_index=True)
        elif page == "Job explorer":
            query = st.text_input(t("搜尋", "Search"))
            st.dataframe(
                [j for j in d["jobs"] if query.lower() in ui_jobs.label(j).lower()],
                hide_index=True,
            )
        elif page == "Applications":
            st.dataframe(d["applications"], hide_index=True)
        elif page == "Analytics":
            st.dataframe(d["snapshots"], hide_index=True)
        else:
            st.json(d["config"])
        return
    required = os.environ.get("CAREER_AGENT_UI_PASSWORD")
    if required:
        if not st.session_state.get("unlocked"):
            with st.form("unlock", clear_on_submit=True):
                value = st.text_input(t("本機存取密碼","Local access password"), type="password")
                if st.form_submit_button(t("解鎖","Unlock")):
                    if hmac.compare_digest(value.encode(), required.encode()):
                        st.session_state.unlocked = True
                        st.rerun()
                    st.error(t("密碼錯誤","Incorrect password"))
            return
        if st.sidebar.button(t("鎖定","Lock")):
            st.session_state.clear()
            st.rerun()
    else:
        st.sidebar.caption(t("僅限私人電腦 · 未設存取密碼", "Private computer only · No access password"))
    directory = profile_directory(args.profile, args.home)
    st.sidebar.caption("Local · " + args.profile)
    if not (directory / "config.json").exists():
        st.title(t("從你的求職目標開始", "Start with a career goal"))
        st.caption(
            t(
                "免帳號、免 API 金鑰。資料保存在本機。",
                "No account or key needed. Your data stays here.",
            )
        )
        with st.form("create"):
            roles = split(
                st.text_input(
                    t("目標職稱，以逗號分隔", "Target roles, comma separated")
                )
            )
            skills = split(st.text_input(t("已具備的技能", "Your skills")))
            regions = split(st.text_input(t("地點偏好", "Location preferences")))
            zone = st.text_input(t("時區", "Time zone"), "Asia/Taipei" if zh else "UTC")
            if st.form_submit_button(t("建立本機資料", "Create local profile")):
                c = default_config(roles, 0, skills, 0)
                c["profile"]["regions"] = regions
                c["policy"].update(
                    mode="general", timezone=zone, currency="TWD" if zh else "USD"
                )
                with profile_lock(directory):
                    save_json(
                        directory / "config.json", validate_config(c), overwrite=False
                    )
                    with Store(directory):
                        pass
                st.rerun()
        return
    ctx = Context(args, zh)
    pages = {
        t("今日重點", "Today"): ui_jobs.today,
        t("職缺瀏覽", "Explorer"): ui_jobs.explorer,
        t("職缺分析", "Job detail"): ui_jobs.detail,
        t("個人資料", "Profile"): ui_profile.profile,
        t("職涯追問", "Career interview"): ui_profile.coach,
        t("投遞管理", "Applications"): ui_jobs.applications,
        t("面試準備", "Interview prep"): ui_jobs.prep,
        t("趨勢", "Analytics"): analytics,
        t("AI 助理", "AI assistant"): ui_profile.assistant,
        t("資料管理", "Data controls"): settings,
    }
    page = st.sidebar.radio(t("功能", "Pages"), list(pages), key="nav")
    st.title(page)
    if st.session_state.pop("saved", False):
        st.success(t("已更新本機資料", "Local data updated"))
    if pages[page] in (ui_jobs.today, ui_profile.profile):

        def begin():
            st.session_state.nav = t("職涯追問", "Career interview")
            st.session_state.start_interview = True

        st.button(t("讓 AI 更了解我", "Get to know me"), on_click=begin, type="primary")
    pages[page](ctx)


if __name__ == "__main__":
    try:
        render()
    except UserError as error:
        st.text(str(error))
    except Exception:
        st.error("Cannot complete action. Check inputs, local files and permissions.")
