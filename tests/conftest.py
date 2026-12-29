import logging
from typing import Any, Optional


class FakeSocket:
    """Minimal socket stand-in: records sends, replays recv chunks."""

    def __init__(self) -> None:
        self.sent = bytearray()
        self.recv_chunks: list[bytes] = []
        self.closed = False
        self.recv_error = False
        self.send_error = False
        self.send_blocking = 0
        self.send_zero = False
        self.send_chunk: Optional[int] = None
        self.connected: Any = None
        self.connect_error = False
        self.blocking: Optional[bool] = None
        self.timeout: Optional[float] = None

    def send(self, data: bytes) -> int:
        if self.send_blocking:
            self.send_blocking -= 1
            raise BlockingIOError()
        if self.send_error:
            raise OSError("send failed")
        if self.send_zero:
            return 0
        size = len(data) if self.send_chunk is None else min(len(data), self.send_chunk)
        self.sent += data[:size]
        return size

    def recv(self, size: int) -> bytes:
        if self.recv_error:
            raise OSError("recv failed")
        if not self.recv_chunks:
            return b""
        return self.recv_chunks.pop(0)

    def connect(self, address: Any) -> None:
        if self.connect_error:
            raise OSError("connect failed")
        self.connected = address

    def settimeout(self, value: Optional[float]) -> None:
        self.timeout = value

    def setblocking(self, value: bool) -> None:
        self.blocking = value

    def close(self) -> None:
        self.closed = True


class FakeBlobs(dict):
    """Blob store that records blob requests instead of sending them."""

    def __init__(self) -> None:
        super().__init__()
        self.requested: list[tuple[str, bytes]] = []

    def get_user_comment(self, blob_hash: bytes) -> None:
        self.requested.append(("comment", blob_hash))

    def get_user_texture(self, blob_hash: bytes) -> None:
        self.requested.append(("texture", blob_hash))

    def get_channel_description(self, blob_hash: bytes) -> None:
        self.requested.append(("description", blob_hash))


class FakeMumble:
    """Stand-in for Mumble used by the users/channels/acl/sound modules."""

    def __init__(self, receive_sound: bool = False) -> None:
        self.receive_sound = receive_sound
        self.Log = logging.getLogger("pymumble-test-fake")
        self.blobs = FakeBlobs()
        self.user = "user"
        self.password = "password"
        self.tokens: list[str] = []
        self.positional = None
        self.udp_active = False
        self.control_socket = FakeSocket()
        self.commands: list[Any] = []
        self.blocking: list[bool] = []
        self.sent: list[tuple[int, Any]] = []
        self.max_message_length = 5000
        self.max_image_length = 131072
        self.users = None

    def execute_command(self, cmd: Any, blocking: bool = True) -> None:
        self.commands.append(cmd)
        self.blocking.append(blocking)

    def last_command(self) -> tuple[int, Any]:
        """Type and protobuf message of the last queued command."""
        return self.commands[-1].type, self.commands[-1].message

    def send_message(self, type: int, message: Any) -> None:
        self.sent.append((type, message))

    def get_max_message_length(self) -> int:
        return self.max_message_length

    def get_max_image_length(self) -> int:
        return self.max_image_length
