import email
import email.policy
import smtplib
import socket
import ssl

import pytest
from aiosmtpd.controller import Controller

from app.channels.base import SendError
from app.channels.email import EmailChannel
from app.config import EmailSettings
from app.messages import Message

MESSAGE = Message(kind="down", subject="[DOWN] demo", body="Target: demo\nReason: timeout")


def settings(**changes):
    values = {
        "host": "127.0.0.1",
        "port": 25,
        "security": "none",
        "sender": "health@example.test",
        "recipients": ("ops@example.test", "boss@example.test"),
    }
    return EmailSettings(**(values | changes))


class FakeSMTP:
    """Stands in for smtplib.SMTP and writes down what the channel does with it."""

    log: list = []
    fail_with: Exception | None = None

    def __init__(self, host, port, timeout=None, **kwargs):
        FakeSMTP.log.append(("connect", host, port, timeout, kwargs.get("context") is not None))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        FakeSMTP.log.append(("quit",))

    def starttls(self, context=None):
        FakeSMTP.log.append(("starttls", isinstance(context, ssl.SSLContext)))

    def login(self, user, password):
        FakeSMTP.log.append(("login", user, password))

    def send_message(self, msg):
        if FakeSMTP.fail_with:
            raise FakeSMTP.fail_with
        FakeSMTP.log.append(("send", msg))


@pytest.fixture(autouse=True)
def fake_smtp_log():
    FakeSMTP.log = []
    FakeSMTP.fail_with = None


def steps():
    return [entry[0] for entry in FakeSMTP.log]


def fake_channel(**changes):
    channel = EmailChannel(settings(**changes))
    channel._smtp = FakeSMTP
    channel._smtp_ssl = FakeSMTP
    return channel


# --- the conversation with the server ----------------------------------------------------------
def test_starttls_comes_before_the_login_so_the_password_is_never_sent_in_clear():
    fake_channel(security="starttls", user="u", password="p").send(MESSAGE)  # noqa: S106
    assert steps() == ["connect", "starttls", "login", "send", "quit"]
    assert ("starttls", True) in FakeSMTP.log  # with a real, verifying TLS context
    assert ("login", "u", "p") in FakeSMTP.log


def test_no_login_when_there_are_no_credentials():
    fake_channel(security="starttls").send(MESSAGE)
    assert "login" not in steps()


def test_security_none_means_no_encryption_at_all():
    fake_channel(security="none").send(MESSAGE)
    assert steps() == ["connect", "send", "quit"]


def test_ssl_uses_an_encrypted_connection_from_the_start():
    fake_channel(security="ssl", port=465).send(MESSAGE)
    assert FakeSMTP.log[0] == ("connect", "127.0.0.1", 465, 10.0, True)
    assert "starttls" not in steps()


def test_the_connection_has_a_timeout():
    fake_channel().send(MESSAGE)
    assert FakeSMTP.log[0][3] == 10.0


def test_the_message_has_the_right_headers_and_text():
    fake_channel().send(MESSAGE)
    msg = next(entry[1] for entry in FakeSMTP.log if entry[0] == "send")
    assert msg["Subject"] == "[DOWN] demo"
    assert msg["From"] == "health@example.test"
    assert msg["To"] == "ops@example.test, boss@example.test"
    assert msg.get_content().strip() == "Target: demo\nReason: timeout"


def test_a_name_in_another_script_is_encoded_properly():
    message = Message(
        kind="down",
        subject="[DOWN] ﺖﺧداﺮپ ﺲﯾوﺮﺳ",
        body="Target: ﺖﺧداﺮپ ﺲﯾوﺮﺳ",
    )
    fake_channel().send(message)
    msg = next(entry[1] for entry in FakeSMTP.log if entry[0] == "send")
    parsed = email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)
    assert parsed["Subject"] == "[DOWN] ﺖﺧداﺮپ ﺲﯾوﺮﺳ"
    assert "ﺖﺧداﺮپ ﺲﯾوﺮﺳ" in parsed.get_content()


def test_it_has_a_name_for_the_logs():
    assert EmailChannel(settings()).name == "email"


# --- what goes wrong ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "permanent"),
    [
        (smtplib.SMTPResponseException(451, b"try again later"), False),
        (smtplib.SMTPResponseException(421, b"service not available"), False),
        (smtplib.SMTPResponseException(499, b"edge of temporary"), False),
        (smtplib.SMTPResponseException(500, b"syntax error"), True),
        (smtplib.SMTPResponseException(550, b"no such user"), True),
        (smtplib.SMTPResponseException(554, b"rejected"), True),
        (smtplib.SMTPAuthenticationError(535, b"bad credentials"), True),
        (smtplib.SMTPRecipientsRefused({"a@b.test": (550, b"no")}), True),
        (smtplib.SMTPServerDisconnected("gone"), False),
        (smtplib.SMTPConnectError(421, b"busy"), False),
        (TimeoutError("slow"), False),
        (ConnectionRefusedError("refused"), False),
        (socket.gaierror("no such host"), False),
        (ssl.SSLCertVerificationError("bad certificate"), True),
        (ssl.SSLError("handshake hiccup"), False),
    ],
)
def test_every_kind_of_failure_becomes_a_send_error(error, permanent):
    FakeSMTP.fail_with = error
    with pytest.raises(SendError) as raised:
        fake_channel().send(MESSAGE)
    assert raised.value.permanent is permanent


def test_the_password_never_appears_in_an_error():
    FakeSMTP.fail_with = smtplib.SMTPAuthenticationError(535, b"login failed for hunter2")
    with pytest.raises(SendError) as raised:
        fake_channel(user="u", password="hunter2").send(MESSAGE)  # noqa: S106
    assert "hunter2" not in str(raised.value)


def test_a_header_that_cannot_be_built_is_a_permanent_error_not_a_crash():
    bad = Message(kind="down", subject="line\nBcc: x@y.test", body="b")
    with pytest.raises(SendError) as raised:
        fake_channel().send(bad)
    assert raised.value.permanent is True
    assert steps() == []  # nothing was sent


# --- a real SMTP server on this computer -----------------------------------------------------
class Inbox:
    def __init__(self, reply="250 OK"):
        self.messages = []
        self.reply = reply

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):  # noqa: N802
        if address.startswith("nobody"):
            return "550 no such user"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):  # noqa: N802
        self.messages.append(envelope)
        return self.reply


@pytest.fixture
def smtp_server():
    started = []

    def start(inbox):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        controller = Controller(inbox, hostname="127.0.0.1", port=port)
        controller.start()
        started.append(controller)
        return port

    yield start
    for controller in started:
        controller.stop()


def test_a_real_server_receives_the_message_for_every_recipient(smtp_server):
    inbox = Inbox()
    port = smtp_server(inbox)
    EmailChannel(settings(port=port)).send(MESSAGE)
    (envelope,) = inbox.messages
    assert envelope.mail_from == "health@example.test"
    assert envelope.rcpt_tos == ["ops@example.test", "boss@example.test"]
    parsed = email.message_from_bytes(envelope.content, policy=email.policy.default)
    assert parsed["Subject"] == "[DOWN] demo"


def test_a_real_server_that_refuses_the_recipient_is_a_permanent_error(smtp_server):
    port = smtp_server(Inbox())
    with pytest.raises(SendError) as raised:
        EmailChannel(settings(port=port, recipients=("nobody@example.test",))).send(MESSAGE)
    assert raised.value.permanent is True


def test_a_real_server_that_says_try_later_is_a_temporary_error(smtp_server):
    port = smtp_server(Inbox(reply="451 try again later"))
    with pytest.raises(SendError) as raised:
        EmailChannel(settings(port=port)).send(MESSAGE)
    assert raised.value.permanent is False


def test_a_real_refused_connection_is_a_temporary_error():
    with pytest.raises(SendError) as raised:
        EmailChannel(settings(port=1)).send(MESSAGE)
    assert raised.value.permanent is False
