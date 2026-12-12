"""Warn the caller shortly before the SIP trunk cuts a call at its time limit.

The hard limit (`max_call_duration` on the dialled call) is what stops billing and
is enforced by LiveKit SIP. This only makes the ending polite: without it the
caller is hung up on mid-sentence.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger("voice_agent.time_limit")

# Seconds before the limit at which the agent starts to say goodbye.
WRAP_UP_LEAD_SECONDS = 15.0

WRAP_UP_INSTRUCTIONS = (
    "The call's time limit is almost reached and the line will disconnect in "
    "a few seconds. In one or two short sentences, in the language the caller "
    "has been using, say the time is up, thank them, and say goodbye. Do not "
    "ask a question or start a new topic."
)


async def wrap_up_before_limit(
    session: Any,
    limit_seconds: float,
    *,
    elapsed_seconds: float = 0.0,
    lead_seconds: float = WRAP_UP_LEAD_SECONDS,
) -> None:
    """Sleep until `lead_seconds` before the limit, then ask for a goodbye."""
    await asyncio.sleep(max(limit_seconds - lead_seconds - elapsed_seconds, 0.0))
    try:
        session.generate_reply(
            instructions=WRAP_UP_INSTRUCTIONS, allow_interruptions=False
        )
    except Exception as error:
        # The trunk limit still ends the call; the goodbye is best effort.
        logger.warning(
            "could not say the time-limit goodbye",
            extra={"error_type": type(error).__name__},
        )
