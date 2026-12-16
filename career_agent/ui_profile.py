"""Explicit actions for the local profile editor and voluntary interview."""

import os
from copy import deepcopy
import streamlit as st
from . import advisor, coaching
from .config import UserError
from .matching import split, WEIGHTS
from .resume import extract
from .state import stable_hash


def profile(ctx):
    t, c, write = ctx.t, ctx.config, ctx.write
    p = c["profile"]
    with st.form("preferences" + stable_hash(p)):
        updated = deepcopy(c)
        u = updated["profile"]
        for key, label in [
            ("roles", "目標職稱"),
            ("skills", "已確認技能"),
            ("regions", "偏好地點"),
            ("companies", "偏好公司"),
            ("missing", "確認缺少的技能"),
        ]:
            u[key] = split(
                st.text_input(t(label, key.title()) + " · ,", ", ".join(p.get(key, [])))
            )
        u["years_experience"] = st.number_input(
            t("相關年資", "Years of experience"),
            0.0,
            70.0,
            float(p["years_experience"]),
        )
        policy = updated["policy"]
        policy["min_annual_cash"] = st.number_input(
            t("最低年薪", "Annual floor"),
            min_value=0.0,
            value=float(policy["min_annual_cash"]),
        )
        policy["currency"] = st.text_input(
            t("幣別", "Currency"), policy["currency"]
        ).upper()
        policy["timezone"] = st.text_input(t("時區", "Time zone"), policy["timezone"])
        policy["min_score"] = st.slider(
            t("最低分", "Threshold"), 0, 100, int(policy["min_score"])
        )
        policy["mode"] = st.selectbox(
            t("資格規則", "Eligibility"),
            ["general", "taiwan"],
            index=int(policy.get("mode") != "general"),
        )
        st.caption(t("初步匹配權重，合計 100", "Preliminary weights must total 100"))
        cols = st.columns(3)
        policy["weights"] = {
            k: cols[i % 3].number_input(k, 0, 100, policy.get("weights", WEIGHTS)[k])
            for i, k in enumerate(WEIGHTS)
        }
        if st.form_submit_button(t("確認修改", "Save changes")):
            if set(map(str.lower, u["missing"])) & set(map(str.lower, u["skills"])):
                raise UserError("Conflicting skills")
            write(lambda db: db.revise(c, updated))
    st.subheader(t("學經歷與成果", "Career history"))
    entries = p.get("entries", [])
    if entries:
        st.dataframe(
            [{k: str(v) for k, v in e.items() if k != "question"} for e in entries],
            hide_index=True,
        )
    index = st.selectbox(
        t("新增或編輯", "Add or edit"),
        range(-1, len(entries)),
        format_func=lambda i: t("新增", "Add") if i < 0 else entries[i]["text"][:50],
    )
    e = entries[index] if index >= 0 else {}
    with st.form("entry" + str(index) + stable_hash(entries)):
        kind = st.selectbox(
            t("類別", "Type"),
            coaching.KINDS,
            index=coaching.KINDS.index(e.get("kind", "experience")),
        )
        text = st.text_area(
            t("期間、角色、專案與成果", "Dates, role, project and impact"),
            e.get("text", ""),
        )
        skills = split(
            st.text_input(t("相關技能", "Skills"), ", ".join(e.get("skills", [])))
        )
        delete = st.checkbox(
            t("移除此筆，技能清單另行編輯", "Remove entry, edit skill list separately"),
            disabled=index < 0,
        )
        if st.form_submit_button(t("確認紀錄", "Confirm entry")):
            result = deepcopy(c)
            if index >= 0:
                result["profile"]["entries"].pop(index)
            if not delete:
                result = coaching.add_entry(
                    result, kind, text, skills, "manual", e.get("question", "")
                )
            write(lambda db: db.revise(c, result))
    if len(ctx.data["history"]) > 1 and st.button(
        t("復原上一版個人資料", "Restore previous revision")
    ):
        write(lambda db: db.revise(c, c | ctx.data["history"][1]))
    st.subheader(t("匯入履歷", "Import résumé"))
    st.caption(
        t(
            "僅在本機解析，每行一筆，最多 100 筆。請核對類別與技能，只勾選要保留的資料。",
            "Local extraction, up to 100 lines. Check categories and tags. Select only rows to keep.",
        )
    )
    upload = st.file_uploader(
        t("履歷檔案", "Résumé"), type=["pdf", "docx", "txt", "md"]
    )
    pasted = st.text_area(t("或貼上文字", "Or paste text"), max_chars=100000)
    if st.button(t("產生草稿", "Build draft")):
        rows = coaching.suggestions(
            extract(upload.name, upload.getvalue()) if upload else pasted
        )
        if not rows:
            raise UserError("No usable text.")
        st.session_state.resume = rows
    if st.session_state.get("resume"):
        rows = st.data_editor(
            st.session_state.resume,
            hide_index=True,
            column_config={
                "kind": st.column_config.SelectboxColumn(
                    options=coaching.KINDS, required=True
                )
            },
        )
        if st.button(t("確認匯入所選項目", "Confirm selected rows")):
            result = c
            for r in rows:
                if r["include"]:
                    result = coaching.add_entry(
                        result,
                        r["kind"],
                        r["text"] or "",
                        split(r["skills"] or ""),
                        "resume",
                    )
            if result is c:
                raise UserError("Select at least one row.")
            del st.session_state.resume
            write(lambda db: db.revise(c, result))


def coach(ctx):
    t, c, write, data = ctx.t, ctx.config, ctx.write, ctx.data
    s = data["session"]
    start = st.session_state.pop("start_interview", False)
    if start and not s.get("active"):
        new = s | dict(active=True, paused=False)
        if not s.get("paused"):
            new.update(count=0, topic="", custom="")
        write(lambda db: db.put("interview_sessions", "main", new))
    if not s.get("active"):
        if s.get("paused") and st.button(t("繼續追問", "Resume")):
            write(
                lambda db: db.put(
                    "interview_sessions", "main", s | dict(active=True, paused=False)
                )
            )
        topic = st.text_input(t("指定主題（選填）", "Optional topic"))
        if st.button(t("讓 AI 更了解我", "Get to know me"), type="primary"):
            write(
                lambda db: db.put(
                    "interview_sessions",
                    "main",
                    s
                    | dict(active=True, topic=topic, count=0, paused=False, custom=""),
                )
            )
        return
    queue = coaching.questions(
        c["profile"], data["jobs"], s, ctx.day, ctx.zh, s.get("topic")
    )
    draft = data["drafts"].get("answer")
    if not queue and not draft:
        st.success(t("目前沒有待補問題", "All caught up"))
        if st.button(t("結束", "Finish")):
            write(
                lambda db: db.put("interview_sessions", "main", s | {"active": False})
            )
        return
    key, q, skill = draft["item"] if draft else queue[0]
    st.progress((s["count"] + 1) / 5, text=f"{s['count'] + 1} / 5")
    st.text(q)
    if not draft:
        with st.expander(t("選用 AI 延伸追問", "Optional AI follow-up")):
            st.caption(
                t(
                    "問題可能含私人經歷，請檢查完整提示詞中的姓名、公司、客戶和機密。",
                    "Check the entire question and prompt for names, employers, clients and confidential content.",
                )
            )
            context = st.text_area(
                t(
                    "補充背景（問題可能包含經歷片段）",
                    "Optional context (question may include career details)",
                ),
                max_chars=2000,
                key="context" + stable_hash(key),
            )
            question_prompt = advisor.prompt(
                "Next question", c["profile"], q + "\n" + context, ctx.zh
            )
            st.code(question_prompt, language=None)
            provider = st.selectbox("Provider", ["Manual", *advisor.KEYS])
            if provider == "Manual":
                pasted = st.text_area(t("貼回 AI 的 JSON", "Paste AI JSON"))
                if st.button(t("使用回覆追問", "Use follow-up"), disabled=not pasted):
                    result = advisor.parse(pasted)
                    write(
                        lambda db: db.put(
                            "interview_sessions",
                            "main",
                            s | {"custom": result["advice"]},
                        )
                    )
            else:
                model = st.text_input("Model ID", key="coach" + provider)
                available = bool(os.getenv(advisor.KEYS[provider]))
                st.text(advisor.KEYS[provider] + (" ✓" if available else " —"))
                if st.button(
                    t("同意傳送一次並產生問題", "Send once to generate a question"),
                    key=stable_hash([provider, model, question_prompt]),
                    disabled=not available or not model,
                ):
                    result = advisor.ask(
                        provider, model, question_prompt, confirmed=True
                    )
                    write(
                        lambda db: db.put(
                            "interview_sessions",
                            "main",
                            s | {"custom": result["advice"]},
                        )
                    )
        answer = st.text_area(
            t("你的回答", "Your answer"),
            key="response" + stable_hash(key),
            max_chars=4000,
        )
        if st.button(t("整理為草稿", "Review draft"), disabled=not answer.strip()):
            write(
                lambda db: db.put(
                    "profile_suggestions",
                    "answer",
                    dict(item=[key, q, skill], text=answer),
                )
            )
        if st.button(t("略過 30 天", "Skip for 30 days")):
            write(
                lambda db: db.put(
                    "interview_sessions", "main", coaching.advance(s, ctx.day, key)
                )
            )
    else:
        confirm(ctx, draft["text"], [skill] if skill else [], "interview", key)
        if st.button(t("捨棄草稿", "Discard draft")):
            write(lambda db: db.put("profile_suggestions", "answer", None))
    if st.button(t("暫停", "Pause")):
        write(
            lambda db: db.put(
                "interview_sessions", "main", s | dict(active=False, paused=True)
            )
        )


def confirm(ctx, text, skills, source, key=""):
    t = ctx.t
    with st.form(source + stable_hash([key, text])):
        default = (
            "achievement"
            if key.startswith("result:")
            else key
            if key in coaching.KINDS
            else "experience"
        )
        kind = st.selectbox(
            t(
                "類別（沒有經驗請選 missing）",
                "Category (use missing for a confirmed gap)",
            ),
            coaching.KINDS,
            index=coaching.KINDS.index(default),
        )
        note = st.text_area(t("核對後的內容", "Review text"), text, max_chars=4000)
        updated = split(
            st.text_input(
                t("只保留已確認技能", "Confirmed tags only"), ", ".join(skills)
            )
        )
        if st.form_submit_button(t("確認寫入個人資料", "Confirm profile update")):
            result = coaching.add_entry(ctx.config, kind, note, updated, source, key)
            session = coaching.advance(ctx.data["session"], ctx.day) if key else None
            st.session_state.pop("advice", None)
            ctx.write(lambda db: db.revise(ctx.config, result, session))


def assistant(ctx):
    t = ctx.t
    mode = st.radio(
        t("使用方式", "Mode"), ["Local", "Manual", "Connected"], horizontal=True
    )
    if mode == "Local":
        st.info(
            t(
                "本機模式已啟用，請至職缺分析或職涯追問。",
                "Local mode is active. Open Job detail or Career interview.",
            )
        )
        return
    task = st.selectbox(t("分析目的", "Task"), advisor.TASKS)
    jobs = {j["key"]: j for j in ctx.data["jobs"]}
    selected = st.selectbox(
        t("加入職缺描述（選填）", "Include job description (optional)"),
        [""] + list(jobs),
        format_func=lambda key: jobs[key]["title"] if key else "—",
    )
    excerpt = st.text_area(
        t(
            "只貼上願意分享的去識別化片段",
            "Paste only a de-identified excerpt you want to share",
        ),
        value=(jobs.get(selected, {}).get("description") or "")[:6000],
        key="excerpt" + selected,
        max_chars=6000,
    )
    preview = advisor.prompt(task, ctx.config["profile"], excerpt, ctx.zh)
    st.warning(
        t(
            "請檢查以下完整提示詞，自動遮蔽可能有遺漏。不要提供姓名、公司、客戶、機密或聯絡方式。",
            "Inspect the full prompt. Redaction is imperfect. Omit names, secrets and contacts.",
        )
    )
    st.code(preview, language=None)
    if mode == "Manual":
        raw = st.text_area(
            t(
                "自行複製到 AI 服務，貼回 JSON",
                "Copy prompt to your assistant and paste JSON here",
            )
        )
        if st.button(t("預覽回覆", "Review reply")):
            st.session_state.advice = (stable_hash(preview), advisor.parse(raw))
    else:
        provider = st.selectbox("Provider", advisor.KEYS.keys())
        model = st.text_input("Model ID", key="model" + provider)
        available = bool(os.getenv(advisor.KEYS[provider]))
        st.text(advisor.KEYS[provider] + (" ✓" if available else " —"))
        token = stable_hash([preview, provider, model])
        if st.button(
            t("同意傳送一次，可能產生費用", "Send once, charges may apply")
            + " · "
            + provider,
            key=token,
            disabled=not available or not model,
        ):
            st.session_state.advice = (
                stable_hash(preview),
                advisor.ask(provider, model, preview, confirmed=True),
            )
    digest, reply = st.session_state.get("advice", (None, None))
    if digest == stable_hash(preview):
        st.text(reply["advice"])
        if task == "Experience summary":
            confirm(ctx, reply["advice"], reply["skills"], "assistant")
        if task == "Next question" and st.button(
            t("用這題開始追問", "Start with this question")
        ):
            ctx.write(
                lambda db: db.put(
                    "interview_sessions",
                    "main",
                    ctx.data["session"]
                    | dict(
                        active=True,
                        count=0,
                        custom=reply["advice"],
                        topic="",
                        paused=False,
                    ),
                )
            )
