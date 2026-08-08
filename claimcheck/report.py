"""Report rendering — markdown for humans, JSON for machines."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .check import Report, Verdict

_ICON = {
    Verdict.INVENTED_ENTITY: "🚩",
    Verdict.VALUE_MISMATCH: "⚠️",
    Verdict.UNVERIFIABLE: "❔",
    Verdict.VERIFIED: "✅",
    Verdict.ACCEPTED: "☑️",
}


def to_markdown(report: Report, title: str = "claim check") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    counts = report.counts()
    total = len(report.findings)
    lines = [
        f"## {ts} — {title}",
        "",
        f"{total} claim(s) checked against {report.records_checked} "
        f"ground-truth record(s).",
        "",
    ]

    if report.ok:
        lines.append("✅ **No unverified claims.** Every stat-bearing "
                     "assertion matches a real record.")
    else:
        lines.append(
            f"🚩 **{len(report.problems)} claim(s) do not match ground truth.**"
        )
        lines.append("")
        for finding in report.problems:
            icon = _ICON[finding.verdict]
            lines.append(
                f"- {icon} **{finding.verdict.value}** "
                f"[{finding.claim.source}] `{finding.claim.segment}`"
            )
            lines.append(f"  - ↳ {finding.detail}")

    if report.unverifiable:
        lines += ["", f"❔ {len(report.unverifiable)} claim(s) could not be "
                      "checked (no entity name to look up). Coverage gap, "
                      "not a detected falsehood:"]
        for finding in report.unverifiable:
            lines.append(f"  - `{finding.claim.segment}`")

    breakdown = ", ".join(
        f"{k}={v}" for k, v in counts.items() if v
    )
    lines += ["", f"<sub>{breakdown}</sub>", ""]
    return "\n".join(lines)


def to_json(report: Report) -> str:
    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "records_checked": report.records_checked,
        "ok": report.ok,
        "counts": report.counts(),
        "findings": [
            {
                "verdict": f.verdict.value,
                "source": f.claim.source,
                "segment": f.claim.segment,
                "claimed": f.claim.values,
                "entities": list(f.claim.entities),
                "detail": f.detail,
                "matched": f.matched.name if f.matched else None,
                "nearest": f.nearest.name if f.nearest else None,
            }
            for f in report.findings
        ],
    }
    return json.dumps(payload, indent=2, sort_keys=True)
