ICON = {"ok": "[ok]", "stale": "[STALE]", "rerun": "[RE-RUN]", "unverified": "[unverified]"}
TITLES = [("files", "Files touched"), ("todos", "Open TODOs"), ("failing", "Failing commands"),
          ("drift", "Drift since session"), ("decision", "Decisions (from transcript)"),
          ("failed", "Failed approaches (from transcript)"), ("next", "Next step (from transcript)")]


def render(s, claims):
    out = ["# Handoff brief", "", f"**Goal:** {s.goal[:300] or '(no user prompt in the transcript)'}", ""]
    n = {k: sum(c.status == k for c in claims) for k in ICON}
    out.append(f"Checks: {n['ok']} ok, {n['stale']} stale, {n['rerun']} to re-run, {n['unverified']} unverified.")
    out.append("Trust [ok]. Re-check [STALE]/[RE-RUN]. [unverified] is the previous agent's word only.")
    for key, title in TITLES:
        rows = [c for c in claims if c.section == key]
        if not rows:
            continue
        out += ["", f"## {title}"]
        for c in rows:
            out.append(f"- {ICON[c.status]} {c.text}" + (f" — {c.why}" if c.why and c.status != "unverified" else ""))
    return "\n".join(out) + "\n"


def plain_summary(s):
    """Baseline: what a transcript-only summary (no repo checks) would say."""
    out = ["# Summary", "", f"Goal: {s.goal[:300] or '(no user prompt in the transcript)'}", "", "Files changed:"]
    out += [f"- {p}" for p in dict.fromkeys(e.path for e in s.edits)]
    out += ["", "Open TODOs:"] + [f"- {t['content']}" for t in s.todos if t.get("status") != "completed"]
    out += ["", "Notes:"] + [f"- {t}" for _, t in s.notes]
    return "\n".join(out) + "\n"


def census(s):
    """Content-free record census: labels and counts only (labels are sanitised in model.label)."""
    total = sum(s.types.values())
    out = [f"vhandoff census ({s.agent}): {total} records, {s.lines.get('total', 0)} lines, "
           f"{s.lines.get('torn', 0)} torn, {s.lines.get('non_object', 0)} non-object",
           f"unknown types: {sum(s.unknown.values())} records ({len(s.unknown)} types), "
           f"{100.0 * sum(s.unknown.values()) / total:.1f}%" if total else "unknown types: 0"]
    for k, n in sorted(s.types.items(), key=lambda kv: (-kv[1], kv[0])):
        out.append(f"  {k}: {n}" + ("   <- unknown" if k.split("/")[0] in s.unknown or k in s.unknown else ""))
    return "\n".join(out) + "\n"
