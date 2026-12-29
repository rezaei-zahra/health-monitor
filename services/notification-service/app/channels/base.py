from typing import Protocol

from app.messages import Message


class SendError(Exception):
    """A channel could not deliver a message.
    `permanent` tells the consumer whether trying again can help: a wrong chat id will be
    wrong tomorrow too, but a busy server may answer in a minute.
    """

    def __init__(self, text: str, permanent: bool = False) -> None:
        super().__init__(text)
        self.permanent = permanent


class Channel(Protocol):
    name: str

    def send(self, message: Message) -> None: ...
