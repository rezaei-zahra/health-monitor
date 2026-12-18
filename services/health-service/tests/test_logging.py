import logging

from app import configure_logging


def test_httpx_does_not_log_every_request_at_info():
    configure_logging("INFO")

    # httpx logs one INFO line per request, which would bury the checker's own lines
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx").isEnabledFor(logging.WARNING)


def test_our_own_loggers_still_follow_log_level():
    configure_logging("DEBUG")

    assert logging.getLogger("app.checker").isEnabledFor(logging.DEBUG)
