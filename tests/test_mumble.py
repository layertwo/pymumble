import logging
import socket as socket_module
import ssl
import struct
import threading
import time
from collections.abc import Iterable
from typing import Any, Optional, cast
from unittest.mock import MagicMock

import pytest

from conftest import FakeSocket
from pymumble_py3 import commands as commands_module
from pymumble_py3 import messages
from pymumble_py3 import mumble as mumble_module
from pymumble_py3 import mumble_pb2, tools
from pymumble_py3.constants import (
    PYMUMBLE_AUDIO_TYPE_CELT_ALPHA,
    PYMUMBLE_AUDIO_TYPE_OPUS,
    PYMUMBLE_AUDIO_TYPE_PING,
    PYMUMBLE_BANDWIDTH,
    PYMUMBLE_CLBK_CONNECTED,
    PYMUMBLE_CLBK_DISCONNECTED,
    PYMUMBLE_CLBK_SOUNDRECEIVED,
    PYMUMBLE_CONN_STATE_AUTHENTICATING,
    PYMUMBLE_CONN_STATE_CONNECTED,
    PYMUMBLE_CONN_STATE_FAILED,
    PYMUMBLE_CONN_STATE_NOT_CONNECTED,
    PYMUMBLE_MSG_TYPES_ACL,
    PYMUMBLE_MSG_TYPES_AUTHENTICATE,
    PYMUMBLE_MSG_TYPES_BANLIST,
    PYMUMBLE_MSG_TYPES_CHANNELREMOVE,
    PYMUMBLE_MSG_TYPES_CHANNELSTATE,
    PYMUMBLE_MSG_TYPES_CODECVERSION,
    PYMUMBLE_MSG_TYPES_CONTEXTACTION,
    PYMUMBLE_MSG_TYPES_CONTEXTACTIONMODIFY,
    PYMUMBLE_MSG_TYPES_CRYPTSETUP,
    PYMUMBLE_MSG_TYPES_PERMISSIONDENIED,
    PYMUMBLE_MSG_TYPES_PERMISSIONQUERY,
    PYMUMBLE_MSG_TYPES_PING,
    PYMUMBLE_MSG_TYPES_QUERYUSERS,
    PYMUMBLE_MSG_TYPES_REJECT,
    PYMUMBLE_MSG_TYPES_REQUESTBLOB,
    PYMUMBLE_MSG_TYPES_SERVERCONFIG,
    PYMUMBLE_MSG_TYPES_SERVERSYNC,
    PYMUMBLE_MSG_TYPES_TEXTMESSAGE,
    PYMUMBLE_MSG_TYPES_UDPTUNNEL,
    PYMUMBLE_MSG_TYPES_USERLIST,
    PYMUMBLE_MSG_TYPES_USERREMOVE,
    PYMUMBLE_MSG_TYPES_USERSTATE,
    PYMUMBLE_MSG_TYPES_USERSTATS,
    PYMUMBLE_MSG_TYPES_VERSION,
    PYMUMBLE_MSG_TYPES_VOICETARGET,
)
from pymumble_py3.errors import CodecNotSupportedError, ConnectionRejectedError
from pymumble_py3.mumble import Mumble, _wrap_socket


class Stop(Exception):
    pass


def make(**kwargs: Any) -> Mumble:
    mumble = Mumble("localhost", "user", **kwargs)
    mumble.init_connection()
    return mumble


def test_constructor() -> None:
    mumble = Mumble("host", "user", debug=True, stereo=True, client_type=1)
    assert mumble.Log.level == logging.DEBUG
    assert mumble.tokens == []
    assert mumble.stereo is True
    assert mumble.client_type == 1
    assert mumble.port == 64738
    assert mumble.positional is None
    assert mumble.receive_sound is False

    mumble = Mumble("host", "user", tokens=["token"])
    assert mumble.Log.level == logging.ERROR
    assert mumble.tokens == ["token"]
    assert mumble.stereo is False


def test_constructor_adds_log_handler_once() -> None:
    first = Mumble("host", "user")
    handler_count = len(first.Log.handlers)
    Mumble("host", "user")
    assert len(first.Log.handlers) == handler_count


def test_stop_without_connection() -> None:
    mumble = Mumble("host", "user")
    mumble.stop()
    assert mumble.exit is True
    assert mumble.control_socket is None


def test_init_warns_when_verification_disabled() -> None:
    with pytest.warns(UserWarning, match="certificate verification is disabled"):
        Mumble("host", "user")


def test_init_does_not_warn_when_verification_enabled(recwarn: pytest.WarningsRecorder) -> None:
    Mumble("host", "user", verify_mode=ssl.CERT_REQUIRED)
    assert not [w for w in recwarn if "certificate verification" in str(w.message)]


def test_wrap_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    context = MagicMock()
    context.wrap_socket.return_value = "wrapped"
    monkeypatch.setattr(mumble_module.ssl, "create_default_context", lambda: context)

    sock = FakeSocket()
    assert (
        _wrap_socket(
            cast(socket_module.socket, sock), "key.pem", "cert.pem", ssl.CERT_REQUIRED, "host"
        )
        == "wrapped"
    )
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    context.load_cert_chain.assert_called_once_with("cert.pem", "key.pem")
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED
    context.wrap_socket.assert_called_once_with(sock, server_hostname="host")

    context.reset_mock()
    _wrap_socket(cast(socket_module.socket, sock))
    assert context.check_hostname is False
    assert context.verify_mode == ssl.CERT_NONE


def test_init_connection() -> None:
    mumble = make()
    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED
    assert mumble.sound_output is None
    assert mumble.server_allow_html is True
    assert mumble.server_max_message_length == 5000
    assert mumble.server_max_image_message_length == 131072
    assert mumble.bandwidth == PYMUMBLE_BANDWIDTH
    assert mumble.receive_buffer == b""
    assert isinstance(mumble.commands, commands_module.Commands)


def test_init_connection_with_sound() -> None:
    mumble = Mumble("localhost", "user")
    mumble.receive_sound = True
    mumble.init_connection()
    assert mumble.sound_output is not None


def connect_mumble(
    monkeypatch: pytest.MonkeyPatch, mumble: Optional[Mumble] = None
) -> tuple[Mumble, FakeSocket, FakeSocket]:
    mumble = mumble or make()
    std_socket = FakeSocket()
    control_socket = FakeSocket()
    monkeypatch.setattr(
        mumble_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket_module.AF_INET, socket_module.SOCK_STREAM, 6, "", ("127.0.0.1", 64738)),
        ],
    )
    monkeypatch.setattr(mumble_module.socket, "socket", lambda *args: std_socket)

    def wrap(
        sock: socket_module.socket,
        keyfile: Optional[str],
        certfile: Optional[str],
        verify_mode: ssl.VerifyMode,
        server_hostname: Optional[str],
    ) -> ssl.SSLSocket:
        setattr(control_socket, "wrap_args", (verify_mode, server_hostname))
        return cast(ssl.SSLSocket, control_socket)

    monkeypatch.setattr(mumble_module, "_wrap_socket", wrap)
    return mumble, std_socket, control_socket


def test_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble, std_socket, control_socket = connect_mumble(monkeypatch)
    assert mumble.connect() == PYMUMBLE_CONN_STATE_AUTHENTICATING
    assert std_socket.timeout == 10
    assert control_socket.connected == ("127.0.0.1", 64738)
    assert control_socket.blocking is False
    assert len(control_socket.sent) > 0
    assert getattr(control_socket, "wrap_args") == (ssl.CERT_NONE, "localhost")


def test_connect_verifies_certificate_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble, std_socket, control_socket = connect_mumble(
        monkeypatch, make(verify_mode=ssl.CERT_REQUIRED, server_hostname="mumble.example")
    )
    assert mumble.connect() == PYMUMBLE_CONN_STATE_AUTHENTICATING
    assert getattr(control_socket, "wrap_args") == (ssl.CERT_REQUIRED, "mumble.example")


def test_connect_tries_next_address(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    first = FakeSocket()
    first.connect_error = True
    second = FakeSocket()
    monkeypatch.setattr(
        mumble_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket_module.AF_INET6, socket_module.SOCK_STREAM, 6, "", ("::1", 64738, 0, 0)),
            (socket_module.AF_INET, socket_module.SOCK_STREAM, 6, "", ("127.0.0.1", 64738)),
        ],
    )
    monkeypatch.setattr(
        mumble_module.socket,
        "socket",
        lambda *args: first if args[0] == socket_module.AF_INET6 else second,
    )
    monkeypatch.setattr(mumble_module, "_wrap_socket", lambda sock, *args: sock)
    assert mumble.connect() == PYMUMBLE_CONN_STATE_AUTHENTICATING
    assert first.closed is True
    assert second.connected == ("127.0.0.1", 64738)


def test_connect_closes_socket_when_tls_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble, std_socket, control_socket = connect_mumble(monkeypatch)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise ssl.SSLError("bad certificate")

    monkeypatch.setattr(mumble_module, "_wrap_socket", fail)
    assert mumble.connect() == PYMUMBLE_CONN_STATE_FAILED
    assert std_socket.closed is True


def test_connect_old_protocol_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mumble_module, "PYMUMBLE_PROTOCOL_VERSION", (1, 4, 3))
    mumble, std_socket, control_socket = connect_mumble(monkeypatch)
    assert mumble.connect() == PYMUMBLE_CONN_STATE_AUTHENTICATING


def test_connect_getaddrinfo_error(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()

    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError("no dns")

    monkeypatch.setattr(mumble_module.socket, "getaddrinfo", fail)
    assert mumble.connect() == PYMUMBLE_CONN_STATE_FAILED


def test_connect_socket_error(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble, std_socket, control_socket = connect_mumble(monkeypatch)
    control_socket.connect_error = True
    assert mumble.connect() == PYMUMBLE_CONN_STATE_FAILED


def test_connect_auth_send_error(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble, std_socket, control_socket = connect_mumble(monkeypatch)
    control_socket.send_error = True
    assert mumble.connect() == PYMUMBLE_CONN_STATE_FAILED


def test_run_connection_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_FAILED)
    with pytest.raises(ConnectionRejectedError):
        mumble.run()


def test_run_reconnect_after_failed_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make(reconnect=True)
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_FAILED)

    calls = {"sleeps": 0}

    def stop(seconds: float) -> None:
        calls["sleeps"] += 1
        if calls["sleeps"] > 1:
            raise Stop()

    monkeypatch.setattr(mumble_module.time, "sleep", stop)
    with pytest.raises(Stop):
        mumble.run()


def test_run_loop_and_disconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_CONNECTED)

    def fail() -> None:
        raise OSError("disconnected")

    monkeypatch.setattr(mumble, "loop", fail)
    events: list[int] = []
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_DISCONNECTED, lambda: events.append(1))
    mumble.run()
    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED
    assert events == [1]


def test_run_loop_and_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make(reconnect=True)
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_CONNECTED)

    def fail() -> None:
        raise OSError("disconnected")

    def stop(seconds: float) -> None:
        raise Stop()

    monkeypatch.setattr(mumble, "loop", fail)
    monkeypatch.setattr(mumble_module.time, "sleep", stop)
    with pytest.raises(Stop):
        mumble.run()


class DeadParent:
    def is_alive(self) -> bool:
        return False


def test_run_with_dead_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make(reconnect=True)
    mumble.parent_thread = DeadParent()  # type: ignore[assignment]
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_FAILED)
    with pytest.raises(ConnectionRejectedError):
        mumble.run()

    mumble = make(reconnect=True)
    mumble.parent_thread = DeadParent()  # type: ignore[assignment]
    monkeypatch.setattr(mumble, "connect", lambda: PYMUMBLE_CONN_STATE_CONNECTED)
    monkeypatch.setattr(mumble, "loop", lambda: (_ for _ in ()).throw(OSError()))
    mumble.run()


def test_loop_processes_commands_and_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    control_socket = FakeSocket()
    mumble.control_socket = control_socket
    mumble.connected = PYMUMBLE_CONN_STATE_CONNECTED
    mumble.sound_output = MagicMock()
    cmd = messages.MoveCmd(1, 2)
    mumble.commands.new_cmd(cmd)
    mumble.send_message = MagicMock()  # type: ignore[method-assign]

    calls = {"time": 0}

    def fake_time() -> float:
        calls["time"] += 1
        return 0.0 if calls["time"] == 1 else 100.0

    monkeypatch.setattr(mumble_module.time, "time", fake_time)
    monkeypatch.setattr(
        mumble_module.select, "select", lambda rlist, wlist, xlist, rate: ([control_socket], [], [])
    )

    def read() -> None:
        mumble.connected = PYMUMBLE_CONN_STATE_NOT_CONNECTED

    mumble.read_control_messages = read  # type: ignore[method-assign]
    mumble.loop()

    assert cmd.response is True
    mumble.sound_output.send_audio.assert_called_once()
    mumble.send_message.assert_called()


def test_loop_socket_error_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    control_socket = FakeSocket()
    mumble.control_socket = control_socket
    mumble.connected = PYMUMBLE_CONN_STATE_CONNECTED
    monkeypatch.setattr(
        mumble_module.select, "select", lambda rlist, wlist, xlist, rate: ([], [], [control_socket])
    )
    mumble.loop()
    assert control_socket.closed is True
    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED


def test_loop_waits_while_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    mumble.control_socket = FakeSocket()
    mumble.connected = PYMUMBLE_CONN_STATE_AUTHENTICATING
    monkeypatch.setattr(mumble_module.time, "time", lambda: 0.0)
    calls = {"select": 0}

    def fake_select(
        rlist: list[Any], wlist: list[Any], xlist: list[Any], rate: float
    ) -> tuple[list[Any], list[Any], list[Any]]:
        calls["select"] += 1
        if calls["select"] == 2:
            mumble.connected = PYMUMBLE_CONN_STATE_NOT_CONNECTED
        return ([], [], [])

    monkeypatch.setattr(mumble_module.select, "select", fake_select)
    mumble.loop()
    assert calls["select"] == 2


def test_loop_dead_parent() -> None:
    mumble = make()
    mumble.connected = PYMUMBLE_CONN_STATE_CONNECTED
    mumble.parent_thread = DeadParent()  # type: ignore[assignment]
    mumble.loop()


def test_ping_and_timeout() -> None:
    mumble = make()
    mumble.control_socket = FakeSocket()
    mumble.ping()
    assert mumble.ping_stats["time_send"] > 0
    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED

    mumble.ping_stats["last_rcv"] = 1
    mumble.ping()
    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED


def test_ping_response() -> None:
    mumble = make()
    mumble.ping_stats = {
        "last_rcv": 0,
        "time_send": int(time.time() * 1000) - 10,
        "nb": 0,
        "avg": 40.0,
        "var": 0.0,
    }
    mumble.ping_response(mumble_pb2.Ping())  # ZeroDivisionError is ignored
    assert mumble.ping_stats["nb"] == 1
    mumble.ping_response(mumble_pb2.Ping())
    assert mumble.ping_stats["nb"] == 2
    assert mumble.ping_stats["last_rcv"] > 0


def test_send_message() -> None:
    mumble = make()
    control_socket = FakeSocket()
    mumble.control_socket = control_socket
    message = mumble_pb2.Version()

    mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, message)
    assert struct.unpack("!HL", control_socket.sent[:6])[0] == PYMUMBLE_MSG_TYPES_VERSION

    setattr(control_socket, "send_chunk", 2)
    mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, message)

    setattr(control_socket, "send_chunk", None)
    control_socket.send_error = True
    with pytest.raises(socket_module.error):
        mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, message)


def test_send_message_waits_for_writable_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    control_socket = FakeSocket()
    control_socket.send_blocking = 1
    mumble.control_socket = control_socket
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], w, []))

    mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, mumble_pb2.Version())

    assert struct.unpack("!HL", control_socket.sent[:6])[0] == PYMUMBLE_MSG_TYPES_VERSION


def test_send_message_zero_write_raises() -> None:
    mumble = make()
    control_socket = FakeSocket()
    control_socket.send_zero = True
    mumble.control_socket = control_socket

    with pytest.raises(ConnectionError):
        mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, mumble_pb2.Version())


def test_send_message_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    control_socket = FakeSocket()
    control_socket.send_blocking = 1
    mumble.control_socket = control_socket
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], [], []))

    with pytest.raises(socket_module.timeout):
        mumble.send_message(PYMUMBLE_MSG_TYPES_VERSION, mumble_pb2.Version())


def test_read_control_messages_marks_closed_socket() -> None:
    mumble = make()
    mumble.control_socket = FakeSocket()  # empty recv means the peer closed
    mumble.connected = PYMUMBLE_CONN_STATE_CONNECTED

    mumble.read_control_messages()

    assert mumble.connected == PYMUMBLE_CONN_STATE_NOT_CONNECTED


def test_read_control_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    mumble = make()
    control_socket = FakeSocket()
    mumble.control_socket = control_socket
    mumble.dispatch_control_message = MagicMock()  # type: ignore[method-assign]

    control_socket.recv_error = True
    mumble.read_control_messages()

    payload = mumble_pb2.Ping().SerializeToString()
    packet = struct.pack("!HL", PYMUMBLE_MSG_TYPES_PING, len(payload)) + payload
    control_socket.recv_error = False
    mumble.receive_buffer = b""
    control_socket.recv_chunks = [packet[:4]]
    mumble.read_control_messages()
    mumble.dispatch_control_message.assert_not_called()

    control_socket.recv_chunks = [packet[4:]]
    mumble.read_control_messages()
    mumble.dispatch_control_message.assert_called_once()

    mumble.receive_buffer = b""
    control_socket.recv_chunks = [
        struct.pack("!HL", PYMUMBLE_MSG_TYPES_PING, len(payload) + 10) + payload
    ]
    mumble.read_control_messages()
    mumble.dispatch_control_message.assert_called_once()


def test_dispatch_all_simple() -> None:
    mumble = make()
    mumble.users = MagicMock()
    mumble.channels = MagicMock()

    cases = [
        (PYMUMBLE_MSG_TYPES_VERSION, mumble_pb2.Version()),
        (PYMUMBLE_MSG_TYPES_AUTHENTICATE, mumble_pb2.Authenticate()),
        (PYMUMBLE_MSG_TYPES_PING, mumble_pb2.Ping()),
        (PYMUMBLE_MSG_TYPES_BANLIST, mumble_pb2.BanList()),
        (PYMUMBLE_MSG_TYPES_QUERYUSERS, mumble_pb2.QueryUsers()),
        (PYMUMBLE_MSG_TYPES_USERLIST, mumble_pb2.UserList()),
        (PYMUMBLE_MSG_TYPES_PERMISSIONQUERY, mumble_pb2.PermissionQuery()),
        (PYMUMBLE_MSG_TYPES_USERSTATS, mumble_pb2.UserStats()),
        (PYMUMBLE_MSG_TYPES_REQUESTBLOB, mumble_pb2.RequestBlob()),
        (PYMUMBLE_MSG_TYPES_CONTEXTACTION, mumble_pb2.ContextAction(action="x")),
        (PYMUMBLE_MSG_TYPES_CHANNELREMOVE, mumble_pb2.ChannelRemove(channel_id=1)),
        (PYMUMBLE_MSG_TYPES_CHANNELSTATE, mumble_pb2.ChannelState(channel_id=1)),
        (PYMUMBLE_MSG_TYPES_USERREMOVE, mumble_pb2.UserRemove(session=1)),
        (PYMUMBLE_MSG_TYPES_USERSTATE, mumble_pb2.UserState(session=1)),
        (PYMUMBLE_MSG_TYPES_VOICETARGET, mumble_pb2.VoiceTarget()),
        (PYMUMBLE_MSG_TYPES_ACL, mumble_pb2.ACL(channel_id=1)),
        (PYMUMBLE_MSG_TYPES_TEXTMESSAGE, mumble_pb2.TextMessage(message="hi")),
        (PYMUMBLE_MSG_TYPES_PERMISSIONDENIED, mumble_pb2.PermissionDenied()),
        (PYMUMBLE_MSG_TYPES_CONTEXTACTIONMODIFY, mumble_pb2.ContextActionModify(action="x")),
    ]
    for message_type, message in cases:
        mumble.dispatch_control_message(message_type, message.SerializeToString())

    mumble.users.update.assert_called()
    mumble.channels.update.assert_called()
    mumble.channels.remove.assert_called_with(1)
    mumble.channels.get.assert_called_with(1)
    mumble.channels.get.return_value.update_acl.assert_called()


def test_dispatch_udp_tunnel() -> None:
    mumble = make()
    mumble.sound_received = MagicMock()  # type: ignore[method-assign]

    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_UDPTUNNEL, b"audio")
    mumble.sound_received.assert_not_called()

    mumble.sound_output = MagicMock()
    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_UDPTUNNEL, b"audio")
    mumble.sound_received.assert_called_once_with(b"audio")


def test_dispatch_server_sync() -> None:
    mumble = make()
    mumble.users = MagicMock()
    mumble.connected = PYMUMBLE_CONN_STATE_AUTHENTICATING
    events: list[int] = []
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_CONNECTED, lambda: events.append(1))

    message = mumble_pb2.ServerSync(session=1, max_bandwidth=1000)
    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_SERVERSYNC, message.SerializeToString())

    assert mumble.connected == PYMUMBLE_CONN_STATE_CONNECTED
    assert events == [1]
    assert mumble.server_max_bandwidth == 1000
    assert mumble.bandwidth == 1000

    connected = make()
    connected.users = MagicMock()
    connected.connected = PYMUMBLE_CONN_STATE_CONNECTED
    connected.dispatch_control_message(PYMUMBLE_MSG_TYPES_SERVERSYNC, message.SerializeToString())


def test_dispatch_reject() -> None:
    mumble = make()
    message = mumble_pb2.Reject(reason="no")
    with pytest.raises(ConnectionRejectedError):
        mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_REJECT, message.SerializeToString())
    assert mumble.connected == PYMUMBLE_CONN_STATE_FAILED


def test_dispatch_crypt_setup() -> None:
    mumble = make()
    mumble.ping = MagicMock()  # type: ignore[method-assign]
    mumble.dispatch_control_message(
        PYMUMBLE_MSG_TYPES_CRYPTSETUP, mumble_pb2.CryptSetup().SerializeToString()
    )
    mumble.ping.assert_called_once()


def test_dispatch_codec_version() -> None:
    mumble = make()
    message = mumble_pb2.CodecVersion(alpha=0, beta=0, prefer_alpha=True, opus=True)

    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_CODECVERSION, message.SerializeToString())
    mumble.sound_output = MagicMock()
    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_CODECVERSION, message.SerializeToString())
    mumble.sound_output.set_default_codec.assert_called_once()


def test_dispatch_unknown_message_type() -> None:
    mumble = make()
    mumble.send_message = MagicMock()  # type: ignore[method-assign]
    mumble.dispatch_control_message(255, b"")
    sent(mumble).assert_not_called()


def test_dispatch_server_config() -> None:
    mumble = make()
    message = mumble_pb2.ServerConfig(
        allow_html=False, message_length=123, image_message_length=456, max_bandwidth=72000
    )
    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_SERVERCONFIG, message.SerializeToString())
    assert mumble.server_allow_html is False
    assert mumble.server_max_message_length == 123
    assert mumble.server_max_image_message_length == 456


def test_set_bandwidth() -> None:
    mumble = make()
    mumble.set_bandwidth(1000)
    assert mumble.bandwidth == 1000

    mumble.server_max_bandwidth = 500
    mumble.set_bandwidth(1000)
    assert mumble.bandwidth == 500

    mumble.sound_output = MagicMock()
    mumble.set_bandwidth(100)
    mumble.sound_output.set_bandwidth.assert_called_once_with(100)


class FakeSound:
    def __init__(
        self, result: "Optional[FakeChunk]" = None, error: Optional[BaseException] = None
    ) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[Any, ...]] = []

    def add(self, *args: Any) -> "Optional[FakeChunk]":
        self.calls.append(args)
        if self.error:
            raise self.error
        return self.result


class FakeChunk:
    duration = 20.0
    size = 10


class FakeUser:
    def __init__(self, sound: FakeSound) -> None:
        self.sound = sound


def opus_packet(
    session: int = 1,
    sequence: int = 0,
    frames: Iterable[tuple[bytes, bool]] = (),
    target: int = 0,
) -> bytes:
    data = bytes([(PYMUMBLE_AUDIO_TYPE_OPUS << 5) | target])
    data += tools.VarInt(session).encode()
    data += tools.VarInt(sequence).encode()
    for payload, terminator in frames:
        size = len(payload) | (0x2000 if terminator else 0)
        data += tools.VarInt(size).encode() + payload
    return data


def celt_packet(
    session: int = 1,
    sequence: int = 0,
    frames: Iterable[tuple[bytes, bool]] = (),
    target: int = 0,
) -> bytes:
    data = bytes([(PYMUMBLE_AUDIO_TYPE_CELT_ALPHA << 5) | target])
    data += tools.VarInt(session).encode()
    data += tools.VarInt(sequence).encode()
    for payload, terminator in frames:
        header = len(payload) | (0 if terminator else 0x80)
        data += bytes([header]) + payload
    return data


def audio_mumble(sound: FakeSound) -> tuple[Mumble, list[tuple[Any, ...]]]:
    mumble = make()
    mumble.users = {1: FakeUser(sound)}  # type: ignore[assignment]
    received: list[tuple[Any, ...]] = []
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, lambda *args: received.append(args))
    return mumble, received


def test_sound_received_ping() -> None:
    mumble, received = audio_mumble(FakeSound(FakeChunk()))
    mumble.sound_received(bytes([PYMUMBLE_AUDIO_TYPE_PING << 5]))
    assert received == []


def test_sound_received_opus() -> None:
    sound = FakeSound(FakeChunk())
    mumble, received = audio_mumble(sound)
    mumble.sound_received(opus_packet(frames=[(b"abc", True)], target=3))
    assert sound.calls == [(b"abc", 0, PYMUMBLE_AUDIO_TYPE_OPUS, 3)]
    assert len(received) == 1


def test_sound_received_opus_without_terminator() -> None:
    sound = FakeSound(FakeChunk())
    mumble, received = audio_mumble(sound)
    mumble.sound_received(opus_packet(frames=[(b"abc", False)]))
    assert len(sound.calls) == 1


def test_sound_received_celt() -> None:
    sound = FakeSound(FakeChunk())
    mumble, received = audio_mumble(sound)
    mumble.sound_received(celt_packet(frames=[(b"ab", False), (b"cd", True)]))
    assert len(sound.calls) == 2


def test_sound_received_empty_frame() -> None:
    sound = FakeSound(FakeChunk())
    mumble, received = audio_mumble(sound)
    mumble.sound_received(opus_packet(frames=[(b"", True)]))
    assert sound.calls == []


def test_sound_received_disabled_user() -> None:
    mumble, received = audio_mumble(FakeSound(None))
    mumble.sound_received(opus_packet(frames=[(b"abc", True)]))
    assert received == []


def test_sound_received_unsupported_codec() -> None:
    mumble, received = audio_mumble(FakeSound(error=CodecNotSupportedError("celt")))
    mumble.sound_received(opus_packet(frames=[(b"abc", True)]))
    assert received == []


def test_sound_received_unknown_user() -> None:
    mumble, received = audio_mumble(FakeSound(FakeChunk()))
    mumble.users = {}  # type: ignore[assignment]
    mumble.sound_received(opus_packet(frames=[(b"abc", True)]))
    assert received == []


def test_setters() -> None:
    mumble = make()
    mumble.set_application_string("app")
    assert mumble.application == "app"

    mumble.set_loop_rate(0.5)
    assert mumble.get_loop_rate() == 0.5

    for profile in ("audio", "voip", "restricted_lowdelay"):
        mumble.set_codec_profile(profile)
        assert mumble.get_codec_profile() == profile
    with pytest.raises(ValueError):
        mumble.set_codec_profile("bad")

    mumble.set_receive_sound(True)
    assert mumble.receive_sound is True
    mumble.set_receive_sound(False)
    assert mumble.receive_sound is False


def test_is_ready() -> None:
    mumble = make()
    mumble.ready_lock.release()
    mumble.is_ready()


def test_execute_command_non_blocking() -> None:
    mumble = make()
    mumble.ready_lock.release()
    cmd = messages.MoveCmd(1, 2)
    lock = mumble.execute_command(cmd, blocking=False)
    assert lock is cmd.lock
    assert mumble.commands.is_cmd()
    mumble.commands.pop_cmd()
    mumble.commands.answer(cmd)


def test_execute_command_blocking() -> None:
    mumble = make()
    mumble.ready_lock.release()
    cmd = messages.MoveCmd(1, 2)
    worker = threading.Thread(target=mumble.execute_command, args=(cmd,))
    worker.start()
    deadline = time.time() + 2
    while not mumble.commands.is_cmd() and time.time() < deadline:
        time.sleep(0.001)
    queued = mumble.commands.pop_cmd()
    assert queued is not None
    mumble.commands.answer(queued)
    worker.join(2)
    assert not worker.is_alive()


def test_execute_command_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mumble_module, "PYMUMBLE_COMMAND_TIMEOUT", 0.01)
    mumble = make()
    mumble.ready_lock.release()
    cmd = messages.MoveCmd(1, 2)
    with pytest.raises(TimeoutError):
        mumble.execute_command(cmd)
    assert not mumble.commands.is_cmd()


def test_commands_discard_ignores_answered_command() -> None:
    commands = commands_module.Commands()
    cmd = messages.MoveCmd(1, 2)
    commands.new_cmd(cmd)
    assert commands.pop_cmd() is cmd
    commands.discard(cmd)
    assert not commands.is_cmd()


def test_execute_command_from_mumble_thread() -> None:
    mumble = make()
    mumble.ready_lock.release()
    mumble.mumble_thread = threading.current_thread()
    cmd = messages.MoveCmd(1, 2)
    mumble.execute_command(cmd)
    assert mumble.commands.is_cmd()
    mumble.commands.pop_cmd()
    mumble.commands.answer(cmd)


def command_mumble() -> Mumble:
    mumble = make()
    mumble.send_message = MagicMock()  # type: ignore[method-assign]
    return mumble


def sent(mumble: Mumble) -> MagicMock:
    """The MagicMock that replaced send_message, typed for call assertions."""
    return cast(MagicMock, mumble.send_message)


def run_command(mumble: Mumble, cmd: messages.Cmd) -> None:
    mumble.commands.new_cmd(cmd)
    mumble.treat_command(cmd)
    assert cmd.response is True
    assert cmd.lock.acquire(False)
    cmd.lock.release()


def test_treat_command_move_and_text() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.MoveCmd(1, 2))
    run_command(mumble, messages.TextMessage(1, 2, "hi"))
    run_command(mumble, messages.TextPrivateMessage(1, "hi"))
    assert sent(mumble).call_count == 3


def test_treat_command_authenticate() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.Authenticate("user", "pass", ["tok"], True))
    message_type, authenticate = sent(mumble).call_args[0]
    assert message_type == PYMUMBLE_MSG_TYPES_AUTHENTICATE
    assert authenticate.username == "user"
    assert authenticate.password == "pass"
    assert list(authenticate.tokens) == ["tok"]
    assert authenticate.opus is True


def test_treat_command_channels() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.CreateChannel(0, "name", False))
    run_command(mumble, messages.RemoveChannel(1))
    run_command(mumble, messages.UpdateChannel({"channel_id": 1, "name": "x"}))
    run_command(mumble, messages.LinkChannel({"channel_id": 1, "add_id": 2}))
    run_command(mumble, messages.UnlinkChannel({"channel_id": 1, "remove_ids": [2, 3]}))
    assert sent(mumble).call_count == 5


def test_treat_command_voice_target() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.VoiceTarget(1, [5]))
    run_command(mumble, messages.VoiceTarget(2, [1, 2]))
    first = sent(mumble).call_args_list[0][0][1]
    second = sent(mumble).call_args_list[1][0][1]
    assert first.targets[0].channel_id == 5
    assert [list(target.session) for target in second.targets] == [[1], [2]]


def test_treat_command_mod_user_state() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.ModUserState(1, {"session": 1}))
    parameters = {
        "session": 1,
        "mute": True,
        "self_mute": True,
        "deaf": True,
        "self_deaf": True,
        "suppress": True,
        "recording": True,
        "comment": "comment",
        "texture": b"texture",
        "user_id": 1,
        "plugin_context": b"context",
        "listening_channel_add": [2],
        "listening_channel_remove": [3],
    }
    run_command(mumble, messages.ModUserState(1, parameters))
    userstate = sent(mumble).call_args_list[-1][0][1]
    assert userstate.comment == "comment"
    assert list(userstate.listening_channel_add) == [2]


def test_treat_command_remove_user_and_acl() -> None:
    mumble = command_mumble()
    run_command(mumble, messages.RemoveUser(1, {"session": 1, "reason": "no", "ban": True}))
    run_command(mumble, messages.QueryACL(1))
    groups: list[dict[str, Any]] = [
        {
            "name": "g",
            "inherited": True,
            "inherit": False,
            "inheritable": True,
            "add": [1],
            "remove": [2],
        },
        {
            "name": "h",
            "inherited": None,
            "inherit": None,
            "inheritable": None,
            "add": [],
            "remove": [],
        },
    ]
    acls: list[dict[str, Any]] = [
        {
            "apply_here": True,
            "apply_subs": False,
            "inherited": False,
            "user_id": 1,
            "group": "g",
            "grant": 2,
            "deny": 3,
        },
        {
            "apply_here": None,
            "apply_subs": None,
            "inherited": True,
            "user_id": None,
            "group": None,
            "grant": None,
            "deny": None,
        },
    ]
    run_command(mumble, messages.UpdateACL(1, True, groups, acls))
    acl_message = sent(mumble).call_args_list[-1][0][1]
    assert len(acl_message.groups) == 2
    assert len(acl_message.acls) == 1


def test_treat_command_unknown() -> None:
    mumble = command_mumble()
    cmd = messages.Cmd()
    mumble.treat_command(cmd)
    sent(mumble).assert_not_called()


def test_treat_command_update_acl_without_inherited() -> None:
    mumble = command_mumble()
    acls: list[dict[str, Any]] = [
        {
            "apply_here": None,
            "apply_subs": None,
            "inherited": None,
            "user_id": 7,
            "group": None,
            "grant": None,
            "deny": None,
        }
    ]
    run_command(mumble, messages.UpdateACL(1, False, [], acls))
    acl_message = sent(mumble).call_args[0][1]
    # inherited keeps the protobuf default (True), so the entry is not sent
    assert acl_message.acls == []


def test_getters_and_my_channel() -> None:
    mumble = make()
    assert mumble.get_max_message_length() == 5000
    assert mumble.get_max_image_length() == 131072

    mumble.channels = {5: "channel"}  # type: ignore[assignment]
    mumble.users.myself = {"channel_id": 5}  # type: ignore[assignment]
    assert mumble.my_channel() == "channel"

    assert mumble.denial_type(0) == "Text"


def test_stop() -> None:
    mumble = make()
    control_socket = FakeSocket()
    mumble.control_socket = control_socket
    mumble.stop()
    assert control_socket.closed is True
    assert mumble.reconnect is None
    assert mumble.exit is True


def test_dispatch_acl_for_removed_channel() -> None:
    mumble = make()
    mumble.channels = {}  # type: ignore[assignment]
    mumble.callbacks = MagicMock()
    message = mumble_pb2.ACL()
    message.channel_id = 99

    mumble.dispatch_control_message(PYMUMBLE_MSG_TYPES_ACL, message.SerializeToString())

    mumble.callbacks.assert_not_called()
