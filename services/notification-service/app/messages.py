"""Turn a state change into the words we send, or decide that it is not worth a message."""

from dataclasses import dataclass

from app.events import StateChange


@dataclass(frozen=True)
class Message:
    kind: str  # "down" or "recovered"
    subject: str
    body: str

    @property
    def text(self) -> str:
        return f"{self.subject}\n\n{self.body}"


def _clean(text: str) -> str:
    """One line of plain, printable text.
    Names and reasons come from users and from the servers we probe. A line break in a name
    could add a header to an email ("Bcc: ...") and an escape code could mess up a terminal.
    """
    printable = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(printable.split())


def message_for(change: StateChange) -> Message | None:
    if change.state == "down" and change.previous != "down":
        kind, label = "down", "DOWN"
    elif change.previous == "down" and change.state == "up":
        kind, label = "recovered", "RECOVERED"
    else:
        return None  # a first probe, or a wobble that does not need anyone's attention
    name = _clean(change.target_name)
    lines = [
        f"Target: {name}",
        f"Change: {change.previous} -> {change.state}",
        f"Time: {change.at.strftime('%Y-%m-%d %H:%M:%S')} UTC",
    ]
    if change.reason:
        lines.append(f"Reason: {_clean(change.reason)}")
    lines.append(f"Event: {change.event_id}")
    return Message(kind=kind, subject=f"[{label}] {name}", body="\n".join(lines))
