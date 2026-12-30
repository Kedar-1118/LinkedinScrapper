"""Pipeline analytics aggregator and dark-themed offline HTML dashboard generator."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from outreach.config.client_config import ANALYTICS_OUTPUT, HISTORY_CSV, RECRUITERS_CSV
from outreach.core.csv_store import load_history, load_recruiters


def compute_metrics(recruiters_df: pd.DataFrame, history_df: pd.DataFrame) -> dict[str, Any]:
    """Compute core outreach KPIs and breakdown tables."""
    rec_statuses = (
        recruiters_df["email_sent_status"].astype(str).str.strip().str.lower()
        if not recruiters_df.empty and "email_sent_status" in recruiters_df.columns
        else pd.Series(dtype=str)
    )

    total_scraped = int(len(recruiters_df))
    pending_count = int((rec_statuses == "pending").sum())
    mismatched_count = int((rec_statuses == "mismatched_role").sum())

    if history_df.empty:
        return {
            "total_scraped": total_scraped,
            "pending": pending_count,
            "mismatched_role": mismatched_count,
            "sent": 0,
            "failed": 0,
            "followups_sent": 0,
            "replies": 0,
            "reply_rate": 0.0,
            "by_candidate": [],
            "by_role": [],
            "daily_volume": [],
            "recent_rows": [],
        }

    status_series = history_df["email_sent_status"].astype(str).str.strip().str.lower()
    sent_df = history_df[status_series == "sent"].copy()
    failed_count = int((status_series == "failed").sum())
    sent_count = int(len(sent_df))

    replied_series = sent_df["replied"].astype(str).str.strip()
    replies_count = int((replied_series == "1").sum())

    followup_nums = pd.to_numeric(sent_df["followup_count"], errors="coerce").fillna(0)
    followups_sent = int(followup_nums.sum())
    reply_rate = round((replies_count / sent_count) * 100.0, 2) if sent_count > 0 else 0.0

    # Breakdown by candidate
    by_candidate: list[dict[str, Any]] = []
    if not sent_df.empty:
        sent_df["_replied_int"] = (sent_df["replied"].astype(str).str.strip() == "1").astype(int)
        sent_df["_followup_int"] = pd.to_numeric(sent_df["followup_count"], errors="coerce").fillna(0).astype(int)
        for cand_name, grp in sent_df.groupby("candidate"):
            c_sent = int(len(grp))
            c_rep = int(grp["_replied_int"].sum())
            c_fu = int(grp["_followup_int"].sum())
            by_candidate.append(
                {
                    "candidate": str(cand_name),
                    "sent": c_sent,
                    "followups": c_fu,
                    "replies": c_rep,
                    "reply_rate": round((c_rep / c_sent) * 100.0, 2) if c_sent else 0.0,
                }
            )
        by_candidate.sort(key=lambda x: x["sent"], reverse=True)

    # Breakdown by role
    by_role: list[dict[str, Any]] = []
    if not sent_df.empty:
        for role_name, grp in sent_df.groupby("role"):
            r_sent = int(len(grp))
            r_rep = int(grp["_replied_int"].sum())
            by_role.append(
                {
                    "role": str(role_name),
                    "sent": r_sent,
                    "replies": r_rep,
                    "reply_rate": round((r_rep / r_sent) * 100.0, 2) if r_sent else 0.0,
                }
            )
        by_role.sort(key=lambda x: x["sent"], reverse=True)

    # Daily volume (last 14 active days)
    daily_volume: list[dict[str, Any]] = []
    if not sent_df.empty:
        dates = sent_df["timestamp"].astype(str).str.slice(0, 10)
        counts = dates.value_counts().sort_index().tail(14)
        daily_volume = [{"date": str(d), "count": int(c)} for d, c in counts.items() if d]

    # Recent outreach records (latest 100)
    recent_df = history_df.tail(100).iloc[::-1]
    recent_rows = [
        {
            "timestamp": str(row.get("timestamp", "")),
            "candidate": str(row.get("candidate", "")),
            "recruiter_name": str(row.get("recruiter_name", "")),
            "recruiter_email": str(row.get("recruiter_email", "")),
            "role": str(row.get("role", "")),
            "status": str(row.get("email_sent_status", "")),
            "followup_count": str(row.get("followup_count", "0")),
            "replied": str(row.get("replied", "0")) == "1",
        }
        for _, row in recent_df.iterrows()
    ]

    return {
        "total_scraped": total_scraped,
        "pending": pending_count,
        "mismatched_role": mismatched_count,
        "sent": sent_count,
        "failed": failed_count,
        "followups_sent": followups_sent,
        "replies": replies_count,
        "reply_rate": reply_rate,
        "by_candidate": by_candidate,
        "by_role": by_role,
        "daily_volume": daily_volume,
        "recent_rows": recent_rows,
    }


def _render_bar_chart(daily_volume: list[dict[str, Any]]) -> str:
    if not daily_volume:
        return '<p class="muted">No outreach activity recorded yet.</p>'
    max_count = max(item["count"] for item in daily_volume) or 1
    bars = []
    for item in daily_volume:
        pct = max(6, int((item["count"] / max_count) * 100))
        d_label = html.escape(item["date"][5:])  # MM-DD
        bars.append(
            f'<div class="bar-col" title="{html.escape(item["date"])}: {item["count"]} sent">'
            f'  <span class="bar-val">{item["count"]}</span>'
            f'  <div class="bar" style="height:{pct}%"></div>'
            f'  <span class="bar-label">{d_label}</span>'
            f"</div>"
        )
    return f'<div class="bar-chart">{"".join(bars)}</div>'


def _render_rows(items: list[dict[str, Any]], columns: list[str], empty_msg: str) -> str:
    if not items:
        return f'<tr><td colspan="{len(columns)}" class="muted center">{html.escape(empty_msg)}</td></tr>'
    out = []
    for item in items:
        tds = "".join(f"<td>{html.escape(str(item.get(col, '')))}</td>" for col in columns)
        out.append(f"<tr>{tds}</tr>")
    return "".join(out)


def generate_html_report(
    recruiters_csv: str | Path = RECRUITERS_CSV,
    history_csv: str | Path = HISTORY_CSV,
    output_path: str | Path = ANALYTICS_OUTPUT,
) -> Path:
    """Generate a self-contained dark-themed HTML analytics dashboard."""
    recruiters_df = load_recruiters(recruiters_csv)
    history_df = load_history(history_csv)
    metrics = compute_metrics(recruiters_df, history_df)

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    chart_html = _render_bar_chart(metrics["daily_volume"])

    cand_rows = _render_rows(
        metrics["by_candidate"],
        ["candidate", "sent", "followups", "replies", "reply_rate"],
        "No candidate outreach yet.",
    )
    role_rows = _render_rows(
        metrics["by_role"],
        ["role", "sent", "replies", "reply_rate"],
        "No role outreach yet.",
    )

    recent_html_rows = []
    for r in metrics["recent_rows"]:
        badge = '<span class="badge ok">Replied</span>' if r["replied"] else f'<span class="badge">{html.escape(r["status"])}</span>'
        recent_html_rows.append(
            "<tr>"
            f"<td>{html.escape(r['timestamp'])}</td>"
            f"<td>{html.escape(r['candidate'])}</td>"
            f"<td>{html.escape(r['recruiter_name'])}</td>"
            f"<td>{html.escape(r['recruiter_email'])}</td>"
            f"<td>{html.escape(r['role'])}</td>"
            f"<td>{html.escape(r['followup_count'])}</td>"
            f"<td>{badge}</td>"
            "</tr>"
        )
    recent_body = "".join(recent_html_rows) or '<tr><td colspan="7" class="muted center">No records yet.</td></tr>'

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Outreach Analytics Dashboard</title>
<style>
  :root {{
    --bg: #0b1020;
    --surface: #131b31;
    --border: #243154;
    --text: #e6ecf8;
    --muted: #8ea0c6;
    --accent: #4f8cff;
    --accent2: #22d3ee;
    --ok: #22c55e;
    --warn: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 32px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  header {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    border-bottom: 1px solid var(--border);
    padding-bottom: 16px;
    margin-bottom: 24px;
  }}
  h1 {{ margin: 0; font-size: 24px; }}
  .muted {{ color: var(--muted); font-size: 13px; }}
  .center {{ text-align: center; padding: 20px; }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 14px;
    margin-bottom: 24px;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px;
  }}
  .kpi-label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi-value {{ font-size: 28px; font-weight: 700; margin-top: 6px; color: var(--accent2); }}
  .grid-2 {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
    margin-bottom: 24px;
  }}
  @media (max-width: 820px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  h2 {{ margin: 0 0 14px; font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; }}
  .bar-chart {{
    display: flex;
    align-items: flex-end;
    gap: 10px;
    height: 170px;
    padding-top: 12px;
  }}
  .bar-col {{
    flex: 1;
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    align-items: center;
    gap: 4px;
  }}
  .bar {{
    width: 100%;
    max-width: 42px;
    background: linear-gradient(180deg, var(--accent2), var(--accent));
    border-radius: 6px 6px 0 0;
  }}
  .bar-val {{ font-size: 11px; color: var(--text); }}
  .bar-label {{ font-size: 10px; color: var(--muted); }}
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    background: #1f2b49;
    color: var(--muted);
  }}
  .badge.ok {{ background: rgba(34, 197, 94, 0.16); color: var(--ok); }}
  .table-wrap {{ overflow-x: auto; }}
</style>
</head>
<body>
  <div class="container">
    <header>
      <h1>Recruitment &amp; Outreach Analytics</h1>
      <span class="muted">Generated: {html.escape(generated_at)}</span>
    </header>

    <section class="kpis">
      <div class="card"><div class="kpi-label">Total Scraped</div><div class="kpi-value">{metrics['total_scraped']}</div></div>
      <div class="card"><div class="kpi-label">Pending</div><div class="kpi-value">{metrics['pending']}</div></div>
      <div class="card"><div class="kpi-label">Emails Sent</div><div class="kpi-value">{metrics['sent']}</div></div>
      <div class="card"><div class="kpi-label">Follow-Ups</div><div class="kpi-value">{metrics['followups_sent']}</div></div>
      <div class="card"><div class="kpi-label">Replies</div><div class="kpi-value">{metrics['replies']}</div></div>
      <div class="card"><div class="kpi-label">Reply Rate</div><div class="kpi-value">{metrics['reply_rate']}%</div></div>
      <div class="card"><div class="kpi-label">Failed</div><div class="kpi-value">{metrics['failed']}</div></div>
      <div class="card"><div class="kpi-label">Mismatched</div><div class="kpi-value">{metrics['mismatched_role']}</div></div>
    </section>

    <section class="card" style="margin-bottom:24px;">
      <h2>Daily Outreach Volume (Last 14 Active Days)</h2>
      {chart_html}
    </section>

    <section class="grid-2">
      <div class="card table-wrap">
        <h2>Performance by Candidate</h2>
        <table>
          <thead><tr><th>Candidate</th><th>Sent</th><th>Follow-Ups</th><th>Replies</th><th>Reply %</th></tr></thead>
          <tbody>{cand_rows}</tbody>
        </table>
      </div>
      <div class="card table-wrap">
        <h2>Performance by Role</h2>
        <table>
          <thead><tr><th>Role</th><th>Sent</th><th>Replies</th><th>Reply %</th></tr></thead>
          <tbody>{role_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="card table-wrap">
      <h2>Recent Outreach Activity (Latest 100)</h2>
      <table>
        <thead><tr><th>Timestamp</th><th>Candidate</th><th>Recruiter</th><th>Email</th><th>Role</th><th>F/U</th><th>Status</th></tr></thead>
        <tbody>{recent_body}</tbody>
      </table>
    </section>
  </div>
</body>
</html>
"""

    target = Path(output_path)
    target.write_text(doc, encoding="utf-8")
    return target
