import socket
import ssl
import threading
import time
from collections.abc import Iterator

import pytest

from pymumble_py3.tools import InvalidVarInt, VarInt, send_all


def tls_context(protocol: int) -> ssl.SSLContext:
    context = ssl.SSLContext(protocol)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("AECDH-AES128-SHA:@SECLEVEL=0")  # needs no certificate
    return context


@pytest.fixture
def tls_pair() -> Iterator[tuple[ssl.SSLSocket, ssl.SSLSocket]]:
    """A non-blocking client and a blocking server, connected with TLS like the real ones"""
    client, server = socket.socketpair()
    client.settimeout(5)
    server.settimeout(5)
    server_tls = tls_context(ssl.PROTOCOL_TLS_SERVER).wrap_socket(
        server, server_side=True, do_handshake_on_connect=False
    )
    handshake = threading.Thread(target=server_tls.do_handshake)
    handshake.start()
    client_tls = tls_context(ssl.PROTOCOL_TLS_CLIENT).wrap_socket(client)
    handshake.join()
    client_tls.setblocking(False)
    with client_tls, server_tls:
        yield client_tls, server_tls


def test_send_all_waits_for_a_slow_server(
    tls_pair: tuple[ssl.SSLSocket, ssl.SSLSocket],
) -> None:
    client, server = tls_pair
    packet = bytes(range(256)) * 8000
    received = bytearray()

    def read() -> None:
        time.sleep(0.1)  # the buffers are full by then
        while len(received) < len(packet):
            chunk = server.recv(65536)
            if not chunk:  # the client gave up
                break
            received.extend(chunk)

    reader = threading.Thread(target=read)
    reader.start()
    try:
        send_all(client, packet)
    finally:
        client.close()
        reader.join()
    assert received == packet


def test_send_all_gives_up_on_a_stuck_server(
    tls_pair: tuple[ssl.SSLSocket, ssl.SSLSocket],
) -> None:
    client, server = tls_pair
    with pytest.raises(socket.timeout, match="while sending"):
        send_all(client, bytes(5_000_000), timeout=0.05)


@pytest.mark.parametrize(
    "value",
    [
        -200,
        -4,
        -3,
        -1,
        0,
        1,
        0x7F,
        0x80,
        0x3FFF,
        0x4000,
        0x1FFFFF,
        0x200000,
        0xFFFFFFF,
        0x10000000,
        0xFFFFFFFF,
        0x100000000,
    ],
)
def test_varint_roundtrip(value: int) -> None:
    encoded = VarInt(value).encode()
    decoded = VarInt()
    assert decoded.decode(encoded) == len(encoded)
    assert decoded.value == value


def test_varint_decode_invalid() -> None:
    invalid = [
        b"",
        b"\xf8",
        b"\x80",
        b"\xc0\x01",
        b"\xe0\x01\x02",
        b"\xf0\x01\x02\x03",
        b"\xf4" + b"\x00" * 7,
    ]
    for data in invalid:
        with pytest.raises(InvalidVarInt):
            VarInt().decode(data)


def test_varint_decode_repeated_negative_prefix() -> None:
    varint = VarInt()
    assert varint.decode(b"\xf8\xf8") == 1
    assert varint.value == 0
