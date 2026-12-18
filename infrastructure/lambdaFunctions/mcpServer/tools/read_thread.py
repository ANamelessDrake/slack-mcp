from sharedModules.identity import current_agent_id
from sharedModules.slack import agent_client, relay_client
from slack_sdk.errors import SlackApiError

from .send_message import _slack_error

# Relay errors that mean the relay simply is not in the conversation (a DM or a
# group DM), not that the thread is missing. The calling agent is a member of
# its own DMs and group DMs, so these are retried with the agent token.
_RELAY_BLIND = ("channel_not_found", "not_in_channel")


def read_thread(channel: str, thread_ts: str, limit: int = 50) -> dict:
    """Read the replies in one Slack thread.

    Use this after send_message to see responses to that message. `channel` is the
    channel ID and `thread_ts` is the `ts` value that send_message returned.
    Returns messages oldest first, including the thread's first message. Works in
    channels, DMs, and group DMs (multi-person DMs).
    """
    try:
        resp = relay_client().conversations_replies(channel=channel, ts=thread_ts, limit=limit)
    except SlackApiError as e:
        # The relay is not a member of a DM or group DM, so it gets
        # channel_not_found there. The agent whose conversation it is can see it,
        # so fall back to the agent's token before giving up.
        if _slack_error(e) not in _RELAY_BLIND:
            return {"ok": False, "error": _slack_error(e)}
        try:
            resp = agent_client(current_agent_id()).conversations_replies(
                channel=channel, ts=thread_ts, limit=limit
            )
        except SlackApiError as e2:
            return {"ok": False, "error": _slack_error(e2)}

    messages = [
        {
            "user": m.get("user") or m.get("bot_id") or "",
            "text": m.get("text", ""),
            "ts": m.get("ts", ""),
        }
        for m in resp["messages"]
    ]
    return {"ok": True, "messages": messages}
