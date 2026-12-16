"""Private, human-readable Markdown; embedded inputs are escaped, never executed."""

from __future__ import annotations

import html
from pathlib import Path
from urllib.parse import quote

from .config import atomic_write, save_json
from .evidence import WEIGHTS, safe_url

LABELS = {"unknown": "【待確認】", "pending": "【待確認】", "not_applied": "【未投遞】",
          "applied": "【已投遞】待回覆", "interview": "【已投遞】面試", "rejected": "【已投遞】拒絕",
          "offer": "【已投遞】Offer", "withdrawn": "【已投遞】撤回"}


def escape(value) -> str:
    if value is None:
        return "未確認"
    text = str(value).replace("\n", " / ").replace("\r", " ").replace("\t", " ")
    text = "".join(c for c in text if ord(c) >= 32 and not 127 <= ord(c) <= 159)
    # Escape original backslashes FIRST; otherwise a supplied backslash can
    # cancel an inserted Markdown bracket escape and create a misleading link.
    text = html.escape(text, quote=False).replace("\\", "\\\\")
    for symbol in ("|", "`", "[", "]", "*", "_", "~"):
        text = text.replace(symbol, "\\" + symbol)
    return text


def link(label, url) -> str:
    if not safe_url(url):
        return escape(label) + "（缺有效原始連結）"
    # Preserve URL delimiters/escapes, not Markdown table/link delimiters.
    destination = quote(url, safe=":/?=&%#@+-._~")
    return f"[{escape(label)}]({destination})"


def job_table(rows: list[dict]) -> str:
    if not rows:
        return "本區沒有符合條件的職缺。\n"
    lines = ["| 公司 | 職稱／原始頁 | 職缺 ID | 地點／遠端 | 投遞狀態 | 原始頁核實時間 | 客觀分數 | 下一步 |",
             "|---|---|---|---|---|---|---:|---|"]
    for row in rows:
        job, assessment = row["job"], row["assessment"]
        lines.append("| " + " | ".join((escape(job["company"]), link(job["title"], job["url"]),
                     escape(job["key"]),
                     escape(f"{job.get('location', '')} / {job.get('workplace', 'unspecified')}"),
                     LABELS.get(row.get("application_status"), "【待確認】"), escape(job.get("verified_at")),
                     escape(assessment.get("score")), escape(row.get("next_action")))) + " |")
    return "\n".join(lines) + "\n"


def render(snapshot: dict) -> str:
    lines = [f"# 每日職缺｜{snapshot['date']}", "", "## 今日職缺", "", job_table(snapshot["selected"])]
    if snapshot.get("is_demo"):
        lines += ["> **離線示範：公司、職缺、薪資、投遞和證據均為合成資料，不是即時徵才資訊。**", ""]
    lines += [f"日期時區：{escape(snapshot['timezone'])}。保障現金門檻：{snapshot['min_annual_cash']:,.0f} {escape(snapshot['currency'])}。",
              "評分採人工查證紀錄；程式驗證格式、日期和門檻，不聲稱已獨立閱讀每一份人工填入的證據。AI 只提供技能分析建議。", "",
              "## 已投遞／進度獨立追蹤", "",
              "| 公司／職缺 | 職缺 ID | 狀態 | 投遞日 | 最近紀錄日 | 紀錄 |", "|---|---|---|---|---|---|"]
    for item in snapshot["applications"]:
        lines.append("| " + " | ".join((escape(f"{item.get('company', '')} {item.get('title', '')}"), escape(item["key"]),
                     LABELS.get(item["status"], "【待確認】"), escape(item.get("submitted_on")), escape(item.get("updated_on")), escape(item.get("note")))) + " |")
    if not snapshot["applications"]:
        lines += ["", "尚無使用者確認的投遞紀錄。缺少紀錄不代表未投遞。"]
    changes = snapshot["changes"]
    lines += ["", "## 本期變動與候補", ""]
    if changes["baseline_date"]:
        lines += [f"基準：{changes['baseline_date']}。" + ("可與昨日比較。" if changes["comparable_to_yesterday"] else "日期不是昨日，只能與標示的前期比較，無法判定昨日變動。")]
    else:
        lines += ["缺少上一期基準；本次建立初始快照，無法判定昨日變動。"]
    lines += ["", f"首次納入／新增正選 {len(changes['added'])}；內容或分數異動 {len(changes['changed'])}；本期退出 {len(changes['exits'])}；移除候補 {len(changes['expired'])}。", ""]
    for item in changes["added"]:
        lines += [f"- 首次納入本期集合：{link(item['company'] + ' — ' + item['title'], item['url'])}。不代表本日刊登。"]
    for item in changes["changed"]:
        lines += [f"- 異動：{link(item['company'] + ' — ' + item['title'], item['url'])}；分數 {item['old_score']} → {item['new_score']}。"]
    for title, items in (("本期退出", changes["exits"]), ("追蹤中候補", changes["watchlist"]), ("本期移除候補", changes["expired"])):
        lines += ["", f"### {title}", "", "| 職缺 | 原因 | 首次退出 | 日曆天數／連續已觀測日 | 舊分→新分 |", "|---|---|---|---|---|"]
        for item in items:
            lines.append("| " + " | ".join((link(item["company"] + " — " + item["title"], item["url"]), escape(item.get("removal_reason", item["reason"])),
                escape(item["first_exit"]), f"{item['days']} / {item['continuous_days']}", f"{escape(item.get('old_score'))} → {escape(item.get('new_score'))}")) + " |")
    lines += ["", "中間缺日不推測持續未回榜；首次退出日期保留，最長七個日曆日追蹤窗不因缺日延長。已投遞紀錄不隨候補到期刪除。", "",
              "## 分離的推薦排序", "", "以下只納入今日正選；未有獨立評估證據者不列排名，不把缺值當成低分。"]
    for key, title in (("career_ceiling", "職涯上限：5–10 年主觀潛力估計，並非升遷承諾"),
                       ("hiring_difficulty", "錄取難度：由難至易，並非錄取機率"), ("remote", "海外高薪遠端：獨立分數")):
        lines += ["", f"### {title}", ""]
        for index, item in enumerate(snapshot["rankings"][key], 1):
            lines += [f"{index}. {link(item['company'] + ' — ' + item['title'], item['url'])}：{item.get('value', item.get('score'))}；{escape(item.get('note', '獨立遠端權重 20/30/25/15/10'))}"]
        if not snapshot["rankings"][key]:
            lines += ["本期沒有足夠證據可排序的正選。"]
    for title, rows in (("小型外商遠端例外（獨立呈現）", snapshot["exceptions"]), ("待核實線索", snapshot["pending"]), ("不符條件", snapshot["excluded"])):
        lines += ["", f"## {title}", "", job_table(rows)]
        for row in rows:
            lines += [f"- {link(row['job']['title'], row['job']['url'])}：{escape('; '.join(row['assessment']['reasons']))}"]
    if snapshot.get("general"):
        for row in snapshot["selected"]:
            lines.append(f"- {escape(row['job']['title'])} · 匹配 {row['match']['score']} · 資料覆蓋率 {row['match']['coverage']}%")
        return "\n".join(lines) + "\n"
    lines += ["", "## 每職缺證據與準備", "", "客觀權重：技術25%、產業20%、文化15%、薪資15%、通勤10%、治理5%、穩定規模5%、國際科技產品5%。偏好不得重複加分。", ""]
    for row in snapshot["selected"] + snapshot["exceptions"]:
        job, review, assessment = row["job"], row["review"], row["assessment"]
        lines += [f"### {escape(job['company'])} — {link(job['title'], job['url'])}", "",
                  f"職缺 ID：{escape(job['key'])}。固定年現金下限：{assessment['guaranteed_annual_cash']:,.0f} {escape(snapshot['currency'])}。來源更新：{escape(job.get('source_updated_at'))}。",
                  f"企業吸引力：{escape(review.get('company_attraction'))}；個人適合度：{escape(review.get('personal_fit'))}；錄取可行性：{escape(review.get('hiring_feasibility'))}。", "",
                  "| 評分維度 | 分數 | 理由與證據 |", "|---|---:|---|"]
        for key in WEIGHTS:
            item = review["scores"][key]
            lines += [f"| {key} | {item['value']} | {link(item['note'], item['source_url'])}（{escape(item['checked_on'])}） |"]
        lines += ["", "| 已查證條件 | 值 | 證據／日期 |", "|---|---|---|"]
        for key, item in review["facts"].items():
            if item.get("value") is not None:
                lines += [f"| {escape(key)} | {escape(item['value'])} | {link(item.get('note') or '來源', item.get('source_url'))} / {escape(item.get('checked_on'))} |"]
        lines += ["", "| 補充欄位 | 紀錄 |", "|---|---|"]
        for key, value in review.get("metadata", {}).items():
            lines += [f"| {escape(key)} | {escape(value)} |"]
        pay = review["salary"]
        lines += ["", f"薪資來源：{link(pay.get('note') or '固定薪資證據', pay.get('source_url'))}。市場估計：{escape(pay.get('market_estimate'))}；建議談薪：{escape(pay.get('negotiation_target'))}；均非雇主承諾。變動獎金：{escape(pay.get('variable_bonus'))}；股票／crypto：{escape(pay.get('equity_crypto'))}。"]
        if row.get("analysis"):
            advisory = row["analysis"]
            lines += ["", "AI／規則分析（僅建議，不作事實證據）：" + escape(advisory.get("summary")),
                      "待補強：" + escape(", ".join(advisory.get("gaps", [])))]
        lines += [""]
    lines += ["## 來源收集狀態", "", "| 來源 | 核實時間 | 完整讀取 | 錯誤 |", "|---|---|---|---|"]
    for source in snapshot["sources"]:
        lines += [f"| {escape(source['source_key'])} | {escape(source['checked_at'])} | {bool(source['complete'])} | {escape('; '.join(source['errors']))} |"]
    lines += ["", "收集器只查設定的官方 ATS 看板；不自動遍搜 LinkedIn／104／Yourator，不宣稱其他公司無缺。", ""]
    return "\n".join(lines) + "\n"


def write_report(directory: Path, snapshot: dict) -> Path:
    reports = directory / "reports"
    path = reports / f"{snapshot['date']}.md"
    # Snapshot is canonical; regenerate a missing/corrupt export without rewriting historical data.
    atomic_write(path, render(snapshot))
    save_json(reports / f"{snapshot['date']}.json", snapshot)
    return path
