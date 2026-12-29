from threading import Event

from google.protobuf.message import Message


class Cmd:
    """Define a message queued for the pymumble thread to send to the murmur server"""

    def __init__(self, type: int, message: Message) -> None:
        self.type = type
        self.message = message
        self.done = Event()  # set once the message is sent to the server
