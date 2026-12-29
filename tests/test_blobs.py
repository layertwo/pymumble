import struct
from typing import TYPE_CHECKING, cast

from conftest import FakeMumble
from pymumble_py3.blobs import Blobs
from pymumble_py3.constants import PYMUMBLE_MSG_TYPES_REQUESTBLOB

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


def blob_hash() -> bytes:
    return struct.pack("!5I", 1, 2, 3, 4, 5)


def test_get_user_comment() -> None:
    mumble = FakeMumble()
    blobs = Blobs(cast("Mumble", mumble))
    blobs.get_user_comment(blob_hash())
    assert len(mumble.sent) == 1
    assert mumble.sent[0][0] == PYMUMBLE_MSG_TYPES_REQUESTBLOB
    assert list(mumble.sent[0][1].session_comment) == [1, 2, 3, 4, 5]

    blobs[blob_hash()] = b"cached"
    blobs.get_user_comment(blob_hash())
    assert len(mumble.sent) == 1


def test_get_user_texture() -> None:
    mumble = FakeMumble()
    blobs = Blobs(cast("Mumble", mumble))
    blobs.get_user_texture(blob_hash())
    assert list(mumble.sent[0][1].session_texture) == [1, 2, 3, 4, 5]

    blobs[blob_hash()] = b"cached"
    blobs.get_user_texture(blob_hash())
    assert len(mumble.sent) == 1


def test_get_channel_description() -> None:
    mumble = FakeMumble()
    blobs = Blobs(cast("Mumble", mumble))
    blobs.get_channel_description(blob_hash())
    assert list(mumble.sent[0][1].channel_description) == [1, 2, 3, 4, 5]

    blobs[blob_hash()] = b"cached"
    blobs.get_channel_description(blob_hash())
    assert len(mumble.sent) == 1
