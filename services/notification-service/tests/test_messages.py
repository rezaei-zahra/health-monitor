import uuid
from datetime import UTC, datetime

import pytest

from app.events import StateChange
from app.messages import message_for

AT = datetime(2026, 12, 26, 7, 22, 12, tzinfo=UTC)


def change(previous="up", state="down", name="demo", reason="timeout"):
    return StateChange(
        event_id=uuid.UUID("fa023ba5-6b95-4008-9916-4cdbbc737d87"),
        target_id=uuid.UUID("4d983c20-3dc9-4542-8e7a-c3eea5fa4469"),
        target_name=name,
        previous=previous,
        state=state,
        at=AT,
        reason=reason,
    )


@pytest.mark.parametrize("previous", ["up", "degraded", "unknown"])
def test_going_down_is_an_alert(previous):
    message = message_for(change(previous=previous, state="down"))
    assert message.kind == "down"
    assert message.subject == "[DOWN] demo"
    assert "timeout" in message.body


def test_coming_back_from_down_is_a_recovery():
    message = message_for(change(previous="down", state="up", reason=None))
    assert message.kind == "recovered"
    assert message.subject == "[RECOVERED] demo"


@pytest.mark.parametrize(
    ("previous", "state"),
    [
        ("unknown", "up"),
        ("up", "degraded"),
        ("degraded", "up"),
        ("degraded", "degraded"),
        ("down", "degraded"),
        ("down", "down"),
        ("up", "up"),
    ],
)
def test_other_changes_are_not_worth_a_message(previous, state):
    assert message_for(change(previous=previous, state=state)) is None


def test_the_body_says_what_where_and_when():
    body = message_for(change()).body
    assert "Target: demo" in body
    assert "up -> down" in body
    assert "2026-12-26 07:22:12 UTC" in body
    assert "Reason: timeout" in body
    assert "fa023ba5-6b95-4008-9916-4cdbbc737d87" in body


def test_a_recovery_without_a_reason_has_no_reason_line():
    assert "Reason" not in message_for(change(previous="down", state="up", reason=None)).body


def test_the_text_form_is_the_subject_then_the_body():
    message = message_for(change())
    assert message.text == message.subject + "\n\n" + message.body


@pytest.mark.parametrize(
    "name",
    ["a\r\nBcc: evil@example.test", "tab\there", "nul\x00byte", "esc\x1b[31m", "line\u2028sep"],
)
def test_control_characters_in_a_target_name_cannot_break_the_message(name):
    message = message_for(change(name=name))
    assert "\n" not in message.subject
    assert "\r" not in message.subject
    for bad in ("\x00", "\x1b", "\t", "\u2028"):
        assert bad not in message.subject
        assert bad not in message.body
    # the reason can be long text from the probed server: also cleaned
    assert "\r" not in message_for(change(reason="a\r\nb")).body


def test_the_reason_is_cleaned_too():
    body = message_for(change(reason="line one\nline two\x00")).body
    assert "Reason: line one line two" in body
