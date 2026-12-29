import logging
import ssl
import threading
from typing import Any, Optional, cast

from pymumble_py3.acl import Worker
from pymumble_py3.constants import MessageType
from pymumble_py3.mumble import Mumble


class FakeSocket:
    """Minimal socket stand-in: records sends, replays recv chunks."""

    def __init__(self) -> None:
        self.sent = bytearray()
        self.recv_chunks: list[bytes] = []
        self.unread = b""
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
            raise ssl.SSLWantWriteError()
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
        chunk = self.recv_chunks.pop(0)
        self.unread = chunk[size:]
        if self.unread:
            self.recv_chunks.insert(0, self.unread)
        return chunk[:size]

    def pending(self) -> int:
        """Like SSLSocket: what recv() left of the last chunk, which select() does not see"""
        return len(self.unread)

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


class FakeMumble:
    """Stand-in for Mumble used by the users/channels/acl/sound modules."""

    def __init__(self, receive_sound: bool = False) -> None:
        self.receive_sound = receive_sound
        self.Log = logging.getLogger("pymumble-test-fake")
        self.user = "user"
        self.password = "password"
        self.tokens: list[str] = []
        self.positional = None
        self.udp_active = False
        self.protobuf_audio = False
        self.bandwidth = 50000
        self.control_socket = FakeSocket()
        self.commands: list[Any] = []
        self.blocking: list[bool] = []
        self.sent: list[tuple[int, Any]] = []
        self.max_message_length = 5000
        self.max_image_length = 131072
        self.users = None
        self.acl_worker = Worker()
        self.mumble_thread: Optional[threading.Thread] = None

    def is_alive(self) -> bool:
        return True

    def execute_command(self, cmd: Any, blocking: bool = True) -> None:
        self.commands.append(cmd)
        self.blocking.append(blocking)

    def last_command(self) -> tuple[int, Any]:
        """Type and protobuf message of the last queued command."""
        return self.commands[-1].type, self.commands[-1].message

    def send_message(self, type: int, message: Any) -> None:
        self.sent.append((type, message))

    def send_tunnel(self, packet: bytes) -> None:
        self.send_message(MessageType.UDPTUNNEL, packet)

    def send_audio_packet(self, packet: bytes) -> None:
        Mumble.send_tunnel(cast(Mumble, self), packet)

    def get_max_message_length(self) -> int:
        return self.max_message_length

    def get_max_image_length(self) -> int:
        return self.max_image_length
