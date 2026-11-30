"""
Slack client using slack_sdk against a bot token (xoxb).

IMPORTANT GOTCHA — flagged rather than silently worked around: SKILL.md relies on
org-wide Slack search (`slack_search_channels`, `slack search "<client> cancel"`)
via Cowork's MCP connector, which was authenticated as a real user
(bob@advancedmarketers.co). Slack's `search.messages` / `search.channels` API
endpoints only work with a *user* token (xoxp) — a bot token cannot call them at
all, regardless of scopes granted. Two real options, needs a decision before the
cancel-intent and new-channel-detection logic can be ported faithfully:

  1. Provision a user token for Bob (via a Slack app with user-token scopes, or
     an internal integration) instead of / in addition to the bot token.
  2. Restrict this task to channels the bot is a member of and enumerate with
     conversations_list + conversations_history instead of search — misses
     anything outside those channels, which defeats the "search cancel intent
     org-wide" requirement in ACCURACY RULES §2.

Shipping with option 2 silently would quietly break the cancellation safety net
this task exists partly to provide — surface this to Chris/Jaime, don't guess.
"""
from __future__ import annotations

from typing import Any

from slack_sdk import WebClient
from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

from app.config import get_settings


class SlackClient:
    def __init__(self) -> None:
        # join_all_public_channels() hammers conversations.join across
        # hundreds of channels (real count: 750+ in this workspace) and
        # reliably hits Slack's rate limit partway through — this handler
        # retries on 429s honoring Slack's own Retry-After, for every call
        # this client makes, not just join.
        self._client = WebClient(
            token=get_settings().slack_bot_token,
            retry_handlers=[RateLimitErrorRetryHandler(max_retry_count=3)],
        )
        # Per-instance, not per-call -- the SAME SlackClient is reused across
        # every account in a Pulse run (see app/tasks/atlas_report.py), so a
        # user who posts in several accounts' channels only ever costs one
        # real users.info call, not one per message.
        self._user_name_cache: dict[str, str] = {}
        self._workspace_url: str | None = None

    def send_dm(self, user_id: str, text: str) -> dict[str, Any]:
        dm = self._client.conversations_open(users=[user_id])
        channel_id = dm["channel"]["id"]
        return self._client.chat_postMessage(channel=channel_id, text=text)

    def post_message(self, channel_id: str, text: str) -> dict[str, Any]:
        """Plain mrkdwn post as the bot. Link unfurls off -- a ClickUp task
        link would otherwise expand into a large card on every notification."""
        return self._client.chat_postMessage(
            channel=channel_id, text=text, unfurl_links=False, unfurl_media=False,
        )

    def workspace_url(self) -> str | None:
        """Workspace base URL (e.g. https://acme.slack.com/), from auth.test,
        cached per instance. Used to build message permalinks without a
        chat.getPermalink call per message. None on any failure."""
        if self._workspace_url is None:
            try:
                self._workspace_url = self._client.auth_test().get("url") or ""
            except Exception:
                self._workspace_url = ""
        return self._workspace_url or None

    def get_channel_name(self, channel_id: str) -> str | None:
        try:
            return self._client.conversations_info(channel=channel_id)["channel"]["name"]
        except Exception:
            return None

    def list_channels(
        self, *, types: str = "public_channel,private_channel", exclude_archived: bool = False, limit: int = 200,
    ) -> list[dict[str, Any]]:
        channels: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            kwargs: dict[str, Any] = {"types": types, "cursor": cursor, "limit": limit}
            if exclude_archived:
                kwargs["exclude_archived"] = True
            resp = self._client.conversations_list(**kwargs)
            channels.extend(resp["channels"])
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        return channels

    def channel_history(self, channel_id: str, *, oldest_ts: str | None = None) -> list[dict[str, Any]]:
        """Paginates to the full history (or everything since oldest_ts), not
        just the first page — conversations_history caps at 100/page by
        default. This is a known-channel read (a channel ID already in hand),
        which works fine on a bot token; it's org-wide search that's blocked
        on the user-token decision (see module docstring)."""
        messages: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            resp = self._client.conversations_history(channel=channel_id, oldest=oldest_ts, cursor=cursor, limit=200)
            messages.extend(resp["messages"])
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        return messages

    def get_user_display_name(self, user_id: str) -> str:
        """Resolves a raw Slack user ID (the `user` field on a message from
        channel_history) to a human-readable name, for attributing evidence
        quotes to whoever actually said them (2026-09-25). users.info per
        unique ID, not users.list -- most workspace members never post in
        any one account's channel, so fetching the whole directory up front
        would be mostly wasted calls. Falls back to the raw ID on any
        failure (deactivated user, missing scope, bad ID) -- a name lookup
        hiccup should never break the message content itself."""
        if user_id not in self._user_name_cache:
            try:
                profile = self._client.users_info(user=user_id)["user"]
                name = (
                    profile.get("profile", {}).get("display_name")
                    or profile.get("profile", {}).get("real_name")
                    or profile.get("real_name")
                    or profile.get("name")
                    or user_id
                )
                self._user_name_cache[user_id] = name
            except Exception:
                self._user_name_cache[user_id] = user_id
        return self._user_name_cache[user_id]

    def join_channel(self, channel_id: str) -> dict[str, Any]:
        """Requires the channels:join bot scope. Public channels only — Slack has
        no API for a bot to self-join a private channel, see module docstring."""
        return self._client.conversations_join(channel=channel_id)

    def join_all_public_channels(self) -> dict[str, list[str]]:
        """Idempotent — channels the bot is already in are just skipped. Safe to
        re-run any time (e.g. after a new public channel is created).

        Archived channels are skipped without attempting to join — Slack
        rejects that unconditionally (is_archived error) and can never
        succeed, so it doesn't belong in `failed` alongside things worth
        investigating. `is_archived` is already on every row list_channels
        returns, so this costs no extra API call — real workspace count: of
        750 non-member public channels, ~580 were archived on the first run."""
        joined, already_in, skipped_archived, failed = [], [], [], []
        for channel in self.list_channels(types="public_channel"):
            if channel.get("is_member"):
                already_in.append(channel["name"])
                continue
            if channel.get("is_archived"):
                skipped_archived.append(channel["name"])
                continue
            try:
                self.join_channel(channel["id"])
                joined.append(channel["name"])
            except Exception as exc:
                failed.append(f"{channel['name']}: {exc}")
        return {"joined": joined, "already_in": already_in, "skipped_archived": skipped_archived, "failed": failed}
