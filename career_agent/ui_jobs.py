"""Local job and application pages."""

import streamlit as st
from .config import utc_now, UserError, load_config, save_json, validate_config
from .evidence import safe_url, review_template, review_context_hash
from .pipeline import collect
from .state import stable_hash
from .matching import split
from .coaching import prioritize


def label(j):
    return j.get("company", "") + " · " + j.get("title", j["key"])


def table(jobs, t):
    st.dataframe(
        [
            {
                t("公司", "Company"): j["company"],
                t("職稱", "Title"): j["title"],
                t("地點", "Location"): j.get("location"),
                t("初步匹配", "Match"): j["match"].get("score"),
                t("覆蓋率 %", "Coverage %"): j["match"].get("coverage"),
                t("正式分數", "Verified score"): j["score"],
                t("判定", "Decision"): j["assessment"]["disposition"],
                t("回饋", "Feedback"): j["feedback"],
            }
            for j in jobs
        ],
        hide_index=True,
    )


def today(ctx):
    t, d = ctx.t, ctx.data
    leads = [
        j
        for j in d["jobs"]
        if j["status"] == "open"
        and j["assessment"]["disposition"] in ("selected", "pending", "exception")
        and j["feedback"] != "ignore"
        and not any(
            a["key"] == j["canonical"] and a["status"] not in ("pending", "not_applied")
            for a in d["applications"]
        )
    ]
    prep = prioritize(d["applications"], d["jobs"])
    a, b, c = st.columns(3)
    a.metric(
        t("已查證推薦", "Verified"),
        sum(j["assessment"]["disposition"] == "selected" for j in leads),
    )
    b.metric(
        t("待研究", "Leads"),
        sum(j["assessment"]["disposition"] == "pending" for j in leads),
    )
    c.metric(t("面試", "Interviews"), sum(j["status"] == "interview" for j in prep))
    st.subheader(t("今天值得看的職缺", "Today’s shortlist"))
    if leads:
        table(leads[:10], t)
        for j in leads[:3]:
            m = j["match"]
            st.text(
                label(j)
                + "\n"
                + t("符合", "Match")
                + " · "
                + ", ".join(m["matched"] or [j["title"]])
                + "   "
                + t("待確認", "Check")
                + " · "
                + ", ".join(m["unknown"] + j["assessment"]["reasons"])
            )
    else:
        st.info(
            t(
                "在職缺瀏覽貼上 JD 或加入公開職缺來源，並確認目標職稱。",
                "Paste a JD or add a board in Explorer. Check your target titles.",
            )
        )
    st.subheader(t("準備順序與下一步", "Preparation and next actions"))
    for a in sorted(d["applications"], key=lambda a: a.get("due") or "9999"):
        if a.get("action") and a["status"] not in ("rejected", "withdrawn"):
            st.text((a.get("due") or "—") + " · " + label(a) + " · " + a["action"])
    for a in prep[:5]:
        st.text((a.get("interview") or "—") + " · " + label(a) + " · " + a["status"])
    if not prep:
        st.caption(t("還沒有待準備的面試或投遞。", "No upcoming applications yet."))


def explorer(ctx):
    t = ctx.t
    with st.expander(t("貼上職缺", "Paste a job"), expanded=not ctx.data["jobs"]):
        with st.form("manual"):
            company = st.text_input(t("公司", "Company"))
            title = st.text_input(t("職稱", "Title"))
            url = st.text_input("HTTPS URL")
            loc = st.text_input(t("地點", "Location"))
            desc = st.text_area("JD", max_chars=30000)
            req = split(
                st.text_input(
                    t("要比對的技能（逗號分隔）", "Additional skills to compare")
                )
            )
            if st.form_submit_button(t("保存職缺", "Save job")):
                if not all(x.strip() for x in [company, title, desc]) or not safe_url(
                    url
                ):
                    raise UserError("Provide a company, title, JD and HTTPS URL.")
                key = "manual:" + stable_hash(url)[:24]
                job = dict(
                    company=company,
                    title=title,
                    url=url,
                    location=loc,
                    key=key,
                    description=desc,
                    requirements=req,
                    provider="manual",
                    status="open",
                )
                ctx.write(
                    lambda db: db.record_collection(
                        dict(source_key=key, jobs=[job], complete=True), utc_now()
                    )
                )
    with st.expander(t("公開職缺來源", "Public boards")):
        st.dataframe(ctx.config["sources"], hide_index=True)
        with st.form("board"):
            provider = st.selectbox("ATS", ["greenhouse", "lever", "ashby"])
            region = st.selectbox("Region", ["global", "eu"])
            board = st.text_input("Board ID")
            name = st.text_input(t("公司名稱", "Employer"))
            if st.form_submit_button(t("加入來源", "Add board")):

                def add(db):
                    base = load_config(db.directory)
                    if any(
                        s["board"] == board and s["provider"] == provider
                        for s in base["sources"]
                    ):
                        raise UserError("Board already configured")
                    base["sources"].append(
                        dict(
                            provider=provider, board=board, company=name, region=region
                        )
                    )
                    save_json(db.directory / "config.json", validate_config(base))

                ctx.write(add)
        if st.button(
            t("連線更新公開職缺", "Fetch configured boards"),
            disabled=not ctx.config["sources"],
        ):
            ctx.write(lambda db: st.session_state.update(fetch=collect(db, ctx.config)))
        if st.session_state.get("fetch"):
            st.dataframe(st.session_state.fetch)
    query = st.text_input(
        t("搜尋公司、職稱、地點", "Company, title or location")
    ).casefold()
    selected = st.selectbox(
        t("篩選", "Filter"),
        ["all", "selected", "pending", "excluded", "favorite", "ignore", "other"],
    )
    jobs = [
        j
        for j in ctx.data["jobs"]
        if query in (label(j) + " " + j.get("location", "")).casefold()
        and selected in ("all", j["assessment"]["disposition"], j["feedback"])
    ]
    sort = st.selectbox(t("排序", "Sort"), ["ranking", "company", "last_seen"])
    if sort != "ranking":
        jobs.sort(key=lambda j: j.get(sort, ""), reverse=sort == "last_seen")
    if jobs:
        table(jobs, t)


def detail(ctx):
    t, d = ctx.t, ctx.data
    if not d["jobs"]:
        st.info(t("先加入職缺", "Add a job first"))
        return
    options = {j["key"]: j for j in d["jobs"]}
    k = st.selectbox(
        t("職缺", "Job"),
        list(options),
        format_func=lambda key: label(options[key]) + " · " + key[-8:],
    )
    j = options[k]
    if safe_url(j["url"]):
        st.link_button(t("原始職缺", "Original listing"), j["url"])
    st.text(j.get("description", ""))
    table([j], t)
    m = j["match"]
    if m:
        for key, cn in [
            ("matched", "已具備"),
            ("demonstrated", "有實例"),
            ("unknown", "待確認"),
            ("missing", "確認缺少"),
        ]:
            st.text(t(cn, key.title()) + " · " + (", ".join(m[key]) or "—"))
        st.caption(
            t(
                "依職缺關鍵字比對，提及不代表必備。下列為各已知維度的符合比例。",
                "Mentions may be optional. Match by known dimension.",
            )
        )
        parts = m["components"]
        if "company" in parts:
            st.text(
                t(
                    "符合偏好公司" if parts["company"] else "不在偏好公司清單",
                    "Preferred employer"
                    if parts["company"]
                    else "Outside preferred employers",
                )
            )
        else:
            st.text(
                t(
                    "未設定偏好公司，無法判斷公司適配度。",
                    "Set employer preferences to compare this company.",
                )
            )
        st.json(parts)
        st.text(" · ".join(j["assessment"]["reasons"]))
    else:
        st.info(
            t(
                "職稱未符合目標，可在個人資料新增關鍵字。",
                "Title outside targets. Add a role keyword in Profile.",
            )
        )
    feedback = st.selectbox(
        t("回饋", "Feedback"),
        ["favorite", "ignore", "salary", "role", "company", "incorrect", ""],
        key="fb" + k,
    )
    if st.button(t("儲存回饋", "Save feedback")):
        ctx.write(lambda db: db.put("job_feedback", k, feedback))
    if ctx.config["policy"].get("mode") == "general" and m:
        with st.expander(t("人工核實條件", "Review eligibility")):
            st.caption(
                t(
                    "請開啟原始職缺核對。無學歷門檻且已核實時可選 Yes。",
                    "Verify against the original listing. Use Yes for confirmed absence of a degree requirement.",
                )
            )
            with st.form("review" + k):
                review = review_template(j)
                for name, cn in [
                    ("location_eligible", "地點符合"),
                    ("experience_eligible", "經驗符合"),
                    ("degree_eligible", "學歷符合"),
                    ("employment_confirmed", "有資格受僱"),
                ]:
                    value = st.selectbox(t(cn, name), ["?", "Yes", "No"])
                    review["facts"][name]["value"] = {
                        "?": None,
                        "Yes": True,
                        "No": False,
                    }[value]
                pay = st.number_input(
                    t("已核實年薪下限，未知填 0", "Annual floor, 0 if unknown")
                    + " · "
                    + ctx.config["policy"]["currency"],
                    0,
                )
                note = st.text_area(t("查證依據", "Evidence notes"))
                checked = st.checkbox(
                    t("今天已確認原始職缺仍開放", "Confirmed open at source today")
                )
                if st.form_submit_button(t("取代本次審核", "Replace review")):
                    if not checked or not note.strip():
                        raise UserError("Verify listing and provide supporting notes.")
                    evidence = dict(note=note, checked_on=ctx.day, source_url=j["url"])
                    for item in review["facts"].values():
                        if item["value"] is not None:
                            item.update(evidence)
                    if pay:
                        review["salary"].update(
                            evidence,
                            currency=ctx.config["policy"]["currency"],
                            annual_guaranteed_min=pay,
                        )
                    review["profile_context_hash"] = review_context_hash(ctx.config)

                    def save(db):
                        if j["provider"] == "manual":
                            job = next(row for row in db.jobs() if row["key"] == k)
                            job["verified_at"] = utc_now()
                            db.record_collection(
                                dict(source_key=k, jobs=[job], complete=True), utc_now()
                            )
                        db.save_reviews([review])

                    ctx.write(save)
    elif m:
        st.caption(
            t(
                "台灣進階審核使用 CLI review export / import",
                "Use CLI review export / import for Taiwan policy.",
            )
        )


def applications(ctx):
    t, d = ctx.t, ctx.data
    statuses = [
        "not_applied",
        "pending",
        "applied",
        "interview",
        "offer",
        "rejected",
        "withdrawn",
    ]
    for group in [statuses[:4], statuses[4:]]:
        for col, status in zip(st.columns(len(group)), group):
            col.caption(status)
            for a in d["applications"]:
                if a["status"] == status:
                    with col.container(border=True):
                        st.text(label(a))
                        st.text((a.get("due") or "") + " " + a.get("action", ""))
    options = {j["canonical"]: j for j in d["jobs"]}
    for a in d["applications"]:
        options.setdefault(a["key"], a)
    if not options:
        return
    key = st.selectbox(
        t("更新職缺進度", "Update progress"),
        list(options),
        format_func=lambda k: label(options[k]),
    )
    j = options[key]
    old = next((a for a in d["applications"] if a["key"] == key), {})
    with st.form("apply" + key):
        status = st.selectbox(
            t("進度", "Stage"),
            statuses,
            index=statuses.index(old.get("status", "not_applied")),
        )
        action = st.text_input(t("下一步", "Next action"), old.get("action", ""))
        due = st.date_input(t("期限", "Due"), value=old.get("due") or None)
        day = st.date_input(
            t("面試日期", "Interview date"),
            value=(old.get("interview") or "")[:10] or None,
        )
        hour = st.text_input(
            t("面試時間", "Time") + " (HH:MM)",
            (old.get("interview") or "")[11:] or "09:00",
        )
        important = st.checkbox(t("優先準備", "Important"), old.get("important", False))
        note = st.text_area(t("私人筆記", "Private notes"), old.get("note", ""))
        if st.form_submit_button(t("只更新本機紀錄", "Save locally")):
            from datetime import time

            if not action:
                action = {
                    "applied": t("追蹤回覆", "Follow up"),
                    "pending": t("準備履歷", "Prepare résumé"),
                    "interview": t("準備面試案例", "Prepare interview examples"),
                    "offer": t("確認回覆期限", "Check response deadline"),
                }.get(status, "")
            when = f"{day} {time.fromisoformat(hour).strftime('%H:%M')}" if day else ""
            meta = {k: j.get(k) for k in ("title", "company", "url")} | dict(
                action=action, due=str(due or ""), interview=when, important=important
            )
            ctx.write(
                lambda db: db.add_application(key, status, ctx.day, note, metadata=meta)
            )


def prep(ctx):
    t, d = ctx.t, ctx.data
    ordered = prioritize(d["applications"], d["jobs"])
    if not ordered:
        st.info(
            t(
                "先將職缺進度設為準備中、已投遞或面試",
                "Mark a job pending, applied or interview first.",
            )
        )
    for a in ordered:
        with st.container(border=True):
            st.text(label(a) + " · " + (a.get("interview") or "—"))
            m = next((j["match"] for j in d["jobs"] if j["canonical"] == a["key"]), {})
            st.text(
                t("待準備", "Prepare")
                + " · "
                + ", ".join(m.get("unknown", []) + m.get("missing", []))
            )
            for skill in m.get("matched", [])[:3]:
                st.text(
                    t(
                        f"你如何運用 {skill}？有什麼成果？",
                        f"How did you use {skill}? What changed?",
                    )
                )
            st.caption(
                t(
                    "用情境、任務、行動、結果整理案例",
                    "Structure examples as situation, task, action and result",
                )
            )
            for e in ctx.config["profile"].get("entries", []):
                if e["kind"] == "story" or set(e["skills"]) & set(m.get("matched", [])):
                    st.text(e["text"])
