from threading import Event
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pymumble_py3.mumble_pb2 import Message  # only exists in the .pyi stub


class Cmd:
    """Define a message queued for the pymumble thread to send to the murmur server"""

    def __init__(self, type: int, message: "Message") -> None:
        self.type = type
        self.message = message
        self.done = Event()  # set once the message is sent to the server
