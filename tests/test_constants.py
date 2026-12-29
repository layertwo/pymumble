import struct

from pymumble_py3.constants import (
    PYMUMBLE_CONN_STATE_CONNECTED,
    PYMUMBLE_MSG_TYPES_PING,
    ConnectionState,
    MessageType,
)


def test_message_type_matches_wire_values() -> None:
    assert struct.pack("!H", MessageType.PING) == b"\x00\x03"
    assert MessageType(9) is MessageType.USERSTATE
    assert MessageType.VERSION == 0 and MessageType.SERVERCONFIG == 24


def test_connection_state_values() -> None:
    assert ConnectionState.CONNECTED == 2
    assert ConnectionState(3) is ConnectionState.FAILED


def test_legacy_aliases_are_enum_members() -> None:
    assert PYMUMBLE_MSG_TYPES_PING is MessageType.PING
    assert PYMUMBLE_CONN_STATE_CONNECTED is ConnectionState.CONNECTED
