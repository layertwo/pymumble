import pytest

from pymumble_py3.tools import InvalidVarInt, VarInt, tohex


def test_tohex() -> None:
    assert tohex(b"\x01\x02") == "\n0102"


def test_tohex_groups_and_lines() -> None:
    output = tohex(bytes(range(48)))
    assert output.startswith("\n")
    assert output.count("\n") == 2
    assert "00010203 " in output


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
