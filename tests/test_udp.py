import socket
from collections.abc import Iterator
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock

import pytest

from conftest import FakeMumble
from pymumble_py3 import udp as udp_module
from pymumble_py3.constants import PYMUMBLE_UDP_MAX_UNANSWERED, MessageType
from pymumble_py3.crypto import CryptStateOCB2
from pymumble_py3.mumble_pb2 import CryptSetup
from pymumble_py3.mumble_udp_pb2 import Ping
from pymumble_py3.udp import UdpAudio

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble

KEY, CLIENT_NONCE, SERVER_NONCE = b"k" * 16, b"c" * 16, b"s" * 16
AUDIO = b"\x80" + bytes(range(1, 60))
PROTOBUF_AUDIO = b"\x00" + bytes(range(1, 60))


class Server:
    """The UDP side of a Mumble server, on a real socket"""

    def __init__(self) -> None:
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.settimeout(2)
        self.crypt = CryptStateOCB2()
        self.crypt.set_key(KEY, SERVER_NONCE, CLIENT_NONCE)
        self.client: Any = None

    def receive(self) -> bytes:
        packet, self.client = self.socket.recvfrom(2048)
        return bytes(self.crypt.decrypt(packet, len(packet) - 4))

    def send(self, message: bytes) -> None:
        self.socket.sendto(self.crypt.encrypt(message), self.client)


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(udp_module, "monotonic", clock)
    return clock


@pytest.fixture
def server() -> Iterator[Server]:
    server = Server()
    with server.socket:
        yield server


@pytest.fixture
def mumble(server: Server) -> Any:
    mumble: Any = FakeMumble()
    mumble.control_socket = SimpleNamespace(
        family=socket.AF_INET, getpeername=server.socket.getsockname
    )
    mumble.sound_output = MagicMock()
    mumble.sound_received = MagicMock()
    return mumble


@pytest.fixture
def udp(mumble: Any, server: Server, clock: Clock) -> Iterator[UdpAudio]:
    """Set up, with the first ping waiting at the server"""
    udp = UdpAudio(cast("Mumble", mumble))
    udp.setup(CryptSetup(key=KEY, client_nonce=CLIENT_NONCE, server_nonce=SERVER_NONCE))
    udp.ping()
    yield udp
    udp.close()


def receive(udp: UdpAudio) -> None:
    assert udp.socket is not None
    udp.socket.settimeout(2)
    udp.receive()
    if udp.socket:
        udp.socket.setblocking(False)


def activate(udp: UdpAudio, server: Server) -> None:
    server.send(server.receive())
    receive(udp)


def test_answered_ping_activates(udp: UdpAudio, mumble: Any, server: Server, clock: Clock) -> None:
    assert not mumble.udp_active
    ping = server.receive()
    assert ping[0] == 0x20
    clock.now += 0.05
    server.send(ping)
    receive(udp)
    assert mumble.udp_active
    mumble.sound_output.set_bandwidth.assert_called_once()
    assert udp.pings == 1
    assert udp.ping_average == pytest.approx(50, abs=1)
    mumble.sound_received.assert_not_called()


def test_protobuf_ping(udp: UdpAudio, mumble: Any, server: Server, clock: Clock) -> None:
    mumble.protobuf_audio = True
    server.receive()
    clock.now += 1
    udp.ping()
    ping = server.receive()
    assert ping[0] == 1
    assert Ping.FromString(ping[1:]).timestamp == 101000
    clock.now += 0.05
    server.send(ping)
    receive(udp)
    assert mumble.udp_active
    assert udp.ping_average == pytest.approx(50, abs=1)

    server.send(PROTOBUF_AUDIO)
    receive(udp)
    mumble.sound_received.assert_called_once_with(PROTOBUF_AUDIO)


def test_audio_in_both_directions(udp: UdpAudio, mumble: Any, server: Server) -> None:
    activate(udp, server)
    assert udp.send(AUDIO)
    assert server.receive() == AUDIO
    server.send(AUDIO)
    receive(udp)
    mumble.sound_received.assert_called_once_with(AUDIO)


def test_pings_at_an_interval(udp: UdpAudio, server: Server, clock: Clock) -> None:
    udp.ping()
    assert udp.unanswered == 1
    clock.now += 1
    udp.ping()
    assert udp.unanswered == 2


def test_falls_back_and_recovers(udp: UdpAudio, mumble: Any, server: Server, clock: Clock) -> None:
    activate(udp, server)
    for _ in range(PYMUMBLE_UDP_MAX_UNANSWERED):
        clock.now += 1
        udp.ping()
    assert mumble.udp_active
    assert mumble.sent == []

    for _ in range(2):
        clock.now += 1
        udp.ping()
    assert not mumble.udp_active
    # once: a packet in the tunnel makes the server send its audio there too
    ((type, message),) = mumble.sent
    assert type == MessageType.UDPTUNNEL
    assert message[0] == 0x20 and len(message) >= 2

    activate(udp, server)
    assert mumble.udp_active


def test_no_answer_at_all(udp: UdpAudio, mumble: Any, server: Server, clock: Clock) -> None:
    for _ in range(10):
        clock.now += 1
        udp.ping()
    assert not mumble.udp_active
    assert len(mumble.sent) == 1
    mumble.sound_output.set_bandwidth.assert_not_called()


def test_asks_for_a_resync(udp: UdpAudio, mumble: Any, server: Server, clock: Clock) -> None:
    server.receive()
    server.crypt.encrypt_iv = b"x" * 16  # the client missed too many packets
    server.send(AUDIO)
    receive(udp)
    assert mumble.sent == []  # may be a stray packet

    clock.now += 6
    for _ in range(2):
        server.send(AUDIO)
        receive(udp)
    assert mumble.sent == [(MessageType.CRYPTSETUP, CryptSetup())]
    mumble.sound_received.assert_not_called()

    udp.setup(CryptSetup(server_nonce=bytes(server.crypt.encrypt_iv)))
    assert udp.resyncs == 1
    server.send(AUDIO)
    receive(udp)
    mumble.sound_received.assert_called_once_with(AUDIO)


def test_answers_a_resync_request(udp: UdpAudio, mumble: Any, server: Server) -> None:
    server.receive()
    server.crypt.decrypt_iv = b"x" * 16
    udp.setup(CryptSetup())
    ((type, message),) = mumble.sent
    assert type == MessageType.CRYPTSETUP
    server.crypt.decrypt_iv = message.client_nonce
    udp.send(AUDIO)
    assert server.receive() == AUDIO


@pytest.mark.parametrize(
    "message",
    [
        CryptSetup(key=b"short", client_nonce=CLIENT_NONCE, server_nonce=SERVER_NONCE),
        CryptSetup(server_nonce=SERVER_NONCE),
        CryptSetup(),
    ],
)
def test_no_socket_without_a_valid_key(mumble: Any, message: CryptSetup) -> None:
    udp = UdpAudio(mumble)
    udp.setup(message)
    udp.ping()
    udp.receive()
    assert not udp.send(AUDIO)
    assert udp.socket is None
    assert mumble.sent == []


def test_invalid_nonce_is_ignored(udp: UdpAudio) -> None:
    udp.setup(CryptSetup(server_nonce=b"short"))
    assert udp.resyncs == 0


def test_new_key_replaces_the_socket(udp: UdpAudio, server: Server) -> None:
    first = udp.socket
    udp.setup(CryptSetup(key=KEY, client_nonce=CLIENT_NONCE, server_nonce=SERVER_NONCE))
    assert first is not None and first.fileno() == -1
    assert udp.socket is not None


def test_ignores_short_packets(udp: UdpAudio, mumble: Any, server: Server) -> None:
    server.receive()
    for packet in (b"", b"abcd"):
        server.socket.sendto(packet, server.client)
        receive(udp)
    mumble.sound_received.assert_not_called()


@pytest.mark.parametrize("protobuf, ping", [(False, b"\x20"), (True, b"\x01\xff")])
def test_ignores_a_malformed_ping(
    udp: UdpAudio, mumble: Any, server: Server, protobuf: bool, ping: bytes
) -> None:
    mumble.protobuf_audio = protobuf
    server.receive()
    server.send(ping)
    receive(udp)
    assert udp.pings == 0
    assert not mumble.udp_active


def test_socket_errors_are_not_fatal(udp: UdpAudio, server: Server) -> None:
    server.socket.close()  # the system then reports the port as closed
    for _ in range(3):
        assert udp.send(AUDIO)
        udp.receive()


def test_socket_cannot_be_opened(mumble: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(udp_module.socket, "socket", MagicMock(side_effect=OSError()))
    udp = UdpAudio(mumble)
    udp.setup(CryptSetup(key=KEY, client_nonce=CLIENT_NONCE, server_nonce=SERVER_NONCE))
    udp.ping()
    assert udp.socket is None


def test_refuses_an_insecure_packet(udp: UdpAudio) -> None:
    assert not udp.send(bytes(32))


def test_close(udp: UdpAudio, mumble: Any, server: Server) -> None:
    activate(udp, server)
    udp.close()
    udp.close()
    assert udp.socket is None
    assert not mumble.udp_active


def test_without_outgoing_sound(udp: UdpAudio, mumble: Any, server: Server) -> None:
    mumble.sound_output = None
    activate(udp, server)
    assert mumble.udp_active
