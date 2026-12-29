"""Send a message by email through an SMTP server."""

import smtplib
import ssl
from email.message import EmailMessage

from app.channels.base import SendError
from app.config import EmailSettings
from app.messages import Message


class EmailChannel:
    name = "email"

    def __init__(self, settings: EmailSettings, timeout: float = 10.0) -> None:
        self._settings = settings
        self._timeout = timeout
        # Kept as attributes so a test can replace them.
        self._smtp = smtplib.SMTP
        self._smtp_ssl = smtplib.SMTP_SSL

    def send(self, message: Message) -> None:
        mail = self._build(message)  # before any connection: a bad message must cost nothing
        try:
            with self._connect() as server:
                if self._settings.security == "starttls":
                    # From here on everything, the password included, travels encrypted.
                    server.starttls(context=ssl.create_default_context())
                if self._settings.user:
                    server.login(self._settings.user, self._settings.password)
                server.send_message(mail)
        except smtplib.SMTPAuthenticationError as exc:
            # The server's own words are left out: some servers repeat the user name.
            raise SendError(f"smtp login refused ({exc.smtp_code})", permanent=True) from None
        except smtplib.SMTPRecipientsRefused:
            raise SendError("smtp server refused every recipient", permanent=True) from None
        except smtplib.SMTPResponseException as exc:
            text = exc.smtp_error.decode(errors="replace")[:100]
            raise SendError(
                f"smtp server answered {exc.smtp_code}: {text}", permanent=exc.smtp_code >= 500
            ) from None
        except smtplib.SMTPException as exc:
            raise SendError(f"smtp problem ({type(exc).__name__})") from None
        except ssl.SSLCertVerificationError:
            raise SendError(
                "the smtp server's certificate is not trusted", permanent=True
            ) from None
        except OSError as exc:
            # Refused connection, no such host, timeout: the network may be back in a minute.
            raise SendError(f"smtp server not reachable ({type(exc).__name__})") from None

    def _build(self, message: Message) -> EmailMessage:
        mail = EmailMessage()
        try:
            mail["Subject"] = message.subject
            mail["From"] = self._settings.sender
            mail["To"] = ", ".join(self._settings.recipients)
        except ValueError as exc:
            # A line break in a header. It will not get better by waiting.
            raise SendError(f"the message cannot be built: {exc}", permanent=True) from None
        mail.set_content(message.body)
        return mail

    def _connect(self):
        host, port = self._settings.host, self._settings.port
        if self._settings.security == "ssl":
            return self._smtp_ssl(
                host, port, timeout=self._timeout, context=ssl.create_default_context()
            )
        return self._smtp(host, port, timeout=self._timeout)
