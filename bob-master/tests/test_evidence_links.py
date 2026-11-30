from app.tasks.evidence_links import attach_evidence_urls, zoom_recording_url

SLACK = "https://acme.slack.com/"


def test_clickup_quote_links_to_the_task_from_its_own_tag():
    ctx = ["[ClickUp comment, task 86abc12 (Build site)] waiting on logo files from client"]
    ev = [{"source": "clickup", "speaker": "Unknown", "quote": "waiting on logo files"}]
    attach_evidence_urls(ev, ctx, {}, SLACK)
    assert ev[0]["url"] == "https://app.clickup.com/t/86abc12"


def test_slack_quote_links_to_the_message_permalink():
    line = "[Slack #C0123] Jordan: still waiting on assets"
    ev = [{"source": "slack", "speaker": "Jordan", "quote": "still waiting on assets"}]
    attach_evidence_urls(ev, [line], {line: ("slack", "C0123", "1700000000.123456")}, SLACK)
    assert ev[0]["url"] == "https://acme.slack.com/archives/C0123/p1700000000123456"


def test_slack_quote_has_no_link_without_a_workspace_url():
    line = "[Slack #C0123] Jordan: hi"
    ev = [{"source": "slack", "speaker": "Jordan", "quote": "hi"}]
    attach_evidence_urls(ev, [line], {line: ("slack", "C0123", "1.2")}, None)
    assert ev[0]["url"] is None


def test_zoom_quote_links_to_the_recording_and_uuid_is_encoded():
    line = "[Zoom call, Kickoff, 2026-11-20] Sam: we go live friday"
    url = zoom_recording_url("ab/c+d==")
    assert url == "https://zoom.us/recording/detail?meeting_id=ab%2Fc%2Bd%3D%3D"
    ev = [{"source": "zoom", "speaker": "Sam", "quote": "we go live friday"}]
    attach_evidence_urls(ev, [line], {line: ("zoom", url)}, SLACK)
    assert ev[0]["url"] == url


def test_unmatched_or_unsourced_quote_gets_none_never_a_guess():
    ev = [{"quote": "not in context"}, {"quote": ""}]
    attach_evidence_urls(ev, ["[Slack #C1] A: something else"], {}, SLACK)
    assert [e["url"] for e in ev] == [None, None]


def test_match_ignores_case_and_whitespace():
    ctx = ["[ClickUp comment, task t1 (x)] Waiting   on\nLOGO"]
    ev = [{"quote": "waiting on logo"}]
    attach_evidence_urls(ev, ctx, {}, None)
    assert ev[0]["url"] == "https://app.clickup.com/t/t1"
