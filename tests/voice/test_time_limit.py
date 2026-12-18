"""The goodbye said shortly before the trunk's call time limit."""

import asyncio

from voice_agent import time_limit


class FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.replies: list[dict] = []
        self.fail = fail

    def generate_reply(self, **kwargs) -> None:
        if self.fail:
            raise RuntimeError("session closed")
        self.replies.append(kwargs)


async def test_goodbye_is_requested_before_the_limit_without_interruptions() -> None:
    session = FakeSession()

    await time_limit.wrap_up_before_limit(
        session, 0.05, elapsed_seconds=0.0, lead_seconds=0.02
    )

    (reply,) = session.replies
    assert reply["instructions"] == time_limit.WRAP_UP_INSTRUCTIONS
    assert reply["allow_interruptions"] is False


async def test_goodbye_waits_until_lead_seconds_before_the_limit() -> None:
    session = FakeSession()
    task = asyncio.create_task(
        time_limit.wrap_up_before_limit(session, 10, lead_seconds=2)
    )
    await asyncio.sleep(0.05)

    assert session.replies == []
    task.cancel()


async def test_late_start_says_goodbye_immediately() -> None:
    session = FakeSession()

    await time_limit.wrap_up_before_limit(
        session, 120, elapsed_seconds=200, lead_seconds=15
    )

    assert len(session.replies) == 1


async def test_a_closed_session_never_breaks_the_call() -> None:
    await time_limit.wrap_up_before_limit(FakeSession(fail=True), 0, lead_seconds=0)


def test_default_lead_leaves_time_for_a_short_goodbye() -> None:
    assert 10 <= time_limit.WRAP_UP_LEAD_SECONDS <= 20
