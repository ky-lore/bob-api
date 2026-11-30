"""
Links each verified evidence quote back to the source it came from
(2026-11-30: Atlas's ClientDetail Account pulse card makes each source icon
clickable). Deterministic on purpose: the model is never asked to write a URL
(it could invent one). After _verify_evidence_quotes has confirmed a quote
really appears in an account's gathered context, this finds the first context
line containing it and builds the URL from that line's own source data:

- ClickUp: the "[ClickUp comment, task <id> ...]" tag -> app.clickup.com/t/<id>
- Slack: line_refs (line -> channel + message ts) + the workspace URL
- Zoom: line_refs (line -> recording URL), filled in by atlas_report.py

A quote with no resolvable source simply gets url=None; never a guessed link.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

_CLICKUP_TAG = re.compile(r"^\[ClickUp comment, task ([A-Za-z0-9_-]+)")


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def zoom_recording_url(meeting_uuid: str | None) -> str | None:
    """Zoom web-portal recording page for a meeting instance. Opens for Zoom
    users with access to that recording (host/admin); not a public share link."""
    if not meeting_uuid:
        return None
    return f"https://zoom.us/recording/detail?meeting_id={quote(meeting_uuid, safe='')}"


def _line_url(line: str, line_refs: dict, slack_base_url: str | None) -> str | None:
    m = _CLICKUP_TAG.match(line)
    if m:
        return f"https://app.clickup.com/t/{m.group(1)}"
    ref = line_refs.get(line)
    if not ref:
        return None
    if ref[0] == "slack" and slack_base_url:
        _, channel_id, ts = ref
        return f"{slack_base_url.rstrip('/')}/archives/{channel_id}/p{str(ts).replace('.', '')}"
    if ref[0] == "zoom":
        return ref[1]
    return None


def attach_evidence_urls(
    evidence: list[dict[str, Any]],
    context: list[str],
    line_refs: dict,
    slack_base_url: str | None,
) -> None:
    """Sets e["url"] (str or None) on each evidence dict, in place."""
    normed = [(line, _norm(line)) for line in context]
    for e in evidence:
        q = _norm(e.get("quote") or "")
        e["url"] = None
        if not q:
            continue
        for line, n in normed:
            if q in n:
                e["url"] = _line_url(line, line_refs, slack_base_url)
                break
