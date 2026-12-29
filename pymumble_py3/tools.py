import select
import socket
import ssl
import struct

from pymumble_py3.constants import PYMUMBLE_SEND_TIMEOUT


def send_all(sock: ssl.SSLSocket, packet: bytes, timeout: float = PYMUMBLE_SEND_TIMEOUT) -> None:
    """Send the whole packet, waiting while a non-blocking TLS socket is full."""
    while packet:
        try:
            sent = sock.send(packet)
        except ssl.SSLWantWriteError:
            if not select.select([], [sock], [], timeout)[1]:
                raise socket.timeout("timeout while sending")
            continue
        if sent == 0:
            raise ConnectionError("socket closed while sending")
        packet = packet[sent:]


class InvalidVarInt(Exception):
    pass


# prefix mask, prefix, size in bytes, value mask; covers every possible first byte
VARINT_FORMS = (
    (0x80, 0x00, 1, 0x7F),
    (0xC0, 0x80, 2, 0x3FFF),
    (0xE0, 0xC0, 3, 0x1FFFFF),
    (0xF0, 0xE0, 4, 0xFFFFFFF),
    (0xFC, 0xF0, 5, 0xFFFFFFFF),
    (0xFC, 0xF4, 9, 0xFFFFFFFFFFFFFFFF),
    (0xFC, 0xF8, 0, 0),  # a second negative prefix carries no value
    (0xFC, 0xFC, 1, 0x03),  # small negative number, -3 to 0
)


class VarInt:
    """Implement the varint type used in mumble"""

    def __init__(self, value: int = 0) -> None:
        self.value = value

    def encode(self) -> bytes:
        """Encode an integer in the VarInt format, returning a binary string"""
        result: bytes = b""
        value = abs(self.value)

        if self.value < 0:
            if self.value >= -3:
                return struct.pack("!B", (0b11111100 | value))
            else:
                result = struct.pack("!B", 0b11111000)

        if value <= 0x7F:
            return result + struct.pack("!B", value)
        elif value <= 0x3FFF:
            return result + struct.pack("!H", 0x8000 | value)
        elif value <= 0x1FFFFF:
            return result + struct.pack("!BH", 0xC0 | (value >> 16), 0xFFFF & value)
        elif value <= 0xFFFFFFF:
            return result + struct.pack("!L", 0xE0000000 | value)
        elif value <= 0xFFFFFFFF:
            return result + struct.pack("!BL", 0b11110000, value)
        else:
            return result + struct.pack("!BQ", 0b11110100, value)

    def decode(self, value: bytes) -> int:
        """Decode a VarInt contained in a binary string, returning an integer"""
        if not value:
            raise InvalidVarInt("length can't be 0")

        negative = value[0] & 0xFC == 0xF8
        data = value[1:] if negative else value
        if not data:
            raise InvalidVarInt("Too short negative varint")

        size, mask = next(
            (size, mask)
            for prefix_mask, prefix, size, mask in VARINT_FORMS
            if data[0] & prefix_mask == prefix
        )
        if len(data) < size:
            raise InvalidVarInt("Too short %i bytes varint" % size)

        result = int.from_bytes(data[:size], "big") & mask
        self.value = -result if negative or data[0] >= 0xFC else result

        return size + negative
