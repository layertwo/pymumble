import pytest

from conftest import FakeMumble
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_USERCREATED,
    PYMUMBLE_CLBK_USERREMOVED,
    PYMUMBLE_CLBK_USERUPDATED,
    PYMUMBLE_CMD_AUTHENTICATE,
    PYMUMBLE_CMD_MOVE,
    PYMUMBLE_CMD_TEXTPRIVATEMESSAGE,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError
from pymumble_py3.mumble_pb2 import UserState
from pymumble_py3.users import User, Users


def record(events):
    def callback(name, *args):
        events.append((name, args))

    return callback


def make_users(receive_sound=False):
    mumble = FakeMumble(receive_sound=receive_sound)
    events = []
    users = Users(mumble, record(events))
    mumble.users = users
    return users, mumble, events


def test_users_update_creates_user():
    users, mumble, events = make_users()
    users.update(UserState(session=1, name="alice", channel_id=2))
    assert users[1]["name"] == "alice"
    assert users[1]["channel_id"] == 2
    assert events[0][0] == PYMUMBLE_CLBK_USERCREATED


def test_users_update_existing_user():
    users, mumble, events = make_users()
    users.update(UserState(session=1, name="alice"))
    users.update(UserState(session=1, name="bob"))
    assert users[1]["name"] == "bob"
    assert events[-1][0] == PYMUMBLE_CLBK_USERUPDATED
    assert events[-1][1][1] == {"name": "bob"}


def test_users_update_myself_on_creation():
    users, mumble, events = make_users()
    users.set_myself(1)
    users.update(UserState(session=1, name="me"))
    assert users.myself is users[1]


def test_users_remove():
    users, mumble, events = make_users()
    users.update(UserState(session=1, name="alice"))
    users.remove(UserState(session=1))
    assert 1 not in users
    assert events[-1][0] == PYMUMBLE_CLBK_USERREMOVED

    users.remove(UserState(session=1))


def test_set_myself_existing_and_missing():
    users, mumble, events = make_users()
    users.update(UserState(session=1, name="alice"))
    users.set_myself(1)
    assert users.myself is users[1]
    users.set_myself(99)
    assert users.myself is users[1]


def test_count():
    users, mumble, events = make_users()
    assert users.count() == 0
    users.update(UserState(session=1, name="alice"))
    assert users.count() == 1


def test_user_sound_queue_disabled():
    mumble = FakeMumble()
    user = User(mumble, UserState(session=1))
    assert user.sound is None


def test_user_sound_queue_enabled():
    mumble = FakeMumble(receive_sound=True)
    user = User(mumble, UserState(session=1))
    assert user.sound is not None


def test_user_update_fields():
    mumble = FakeMumble()
    user = User(mumble, UserState(session=1))
    actions = user.update(UserState(session=1, name="alice", actor=2, plugin_identity="id"))
    assert actions == {"actor": 2, "name": "alice"}
    assert "plugin_identity" not in user


def test_user_update_comment_and_texture():
    mumble = FakeMumble()
    user = User(mumble, UserState(session=1))
    user.update(UserState(session=1, comment_hash=b"hash", comment="text"))
    assert mumble.blobs[b"hash"] == "text"

    user.update(UserState(session=1, comment_hash=b"other"))
    assert ("comment", b"other") in mumble.blobs.requested

    user.update(UserState(session=1, texture_hash=b"thash", texture=b"bytes"))
    assert mumble.blobs[b"thash"] == b"bytes"

    user.update(UserState(session=1, texture_hash=b"tother"))
    assert ("texture", b"tother") in mumble.blobs.requested


def test_update_field_unchanged():
    user = User(FakeMumble(), UserState(session=1, name="alice"))
    assert user.update_field("name", "alice") == {}
    assert user.update_field("name", "bob") == {"name": "bob"}


def test_get_property():
    user = User(FakeMumble(), UserState(session=1, name="alice"))
    assert user.get_property("name") == "alice"
    assert user.get_property("missing") is None


def make_user():
    users, mumble, events = make_users()
    users.update(UserState(session=1, name="alice"))
    users.update(UserState(session=2, name="me"))
    users.set_myself(2)
    return users, mumble, events


def last_command(mumble):
    return mumble.commands[-1]


def test_mute_and_unmute():
    users, mumble, events = make_user()
    users[1].mute()
    assert last_command(mumble).parameters == {"session": 1, "mute": True}
    users[1].unmute()
    assert last_command(mumble).parameters == {"session": 1, "mute": False}
    users[2].mute()
    assert last_command(mumble).parameters == {"session": 2, "self_mute": True}
    users[2].unmute()
    assert last_command(mumble).parameters == {"session": 2, "self_mute": False}


def test_deafen_and_undeafen():
    users, mumble, events = make_user()
    users[1].deafen()
    assert last_command(mumble).parameters == {"session": 1, "deaf": True}
    users[1].undeafen()
    assert last_command(mumble).parameters == {"session": 1, "deaf": False}
    users[2].deafen()
    assert last_command(mumble).parameters == {"session": 2, "self_deaf": True}
    users[2].undeafen()
    assert last_command(mumble).parameters == {"session": 2, "self_deaf": False}


def test_suppress_and_unsuppress():
    users, mumble, events = make_user()
    users[1].suppress()
    assert last_command(mumble).parameters == {"session": 1, "suppress": True}
    users[1].unsuppress()
    assert last_command(mumble).parameters == {"session": 1, "suppress": False}


def test_recording():
    users, mumble, events = make_user()
    users[1].recording()
    assert last_command(mumble).parameters == {"session": 1, "recording": True}
    users[1].unrecording()
    assert last_command(mumble).parameters == {"session": 1, "recording": False}


def test_comment_and_texture_and_register():
    users, mumble, events = make_user()
    users[1].comment("hello")
    assert last_command(mumble).parameters == {"session": 1, "comment": "hello"}
    users[1].texture(b"image")
    assert last_command(mumble).parameters == {"session": 1, "texture": b"image"}
    users[1].register()
    assert last_command(mumble).parameters == {"session": 1, "user_id": 0}
    users[1].update_context("ctx")
    assert last_command(mumble).parameters == {"session": 1, "plugin_context": "ctx"}


def test_move_in_without_token():
    users, mumble, events = make_user()
    users[1].move_in(5)
    cmd = last_command(mumble)
    assert cmd.cmd == PYMUMBLE_CMD_MOVE
    assert cmd.parameters == {"session": 2, "channel_id": 5}


def test_move_in_with_token():
    users, mumble, events = make_user()
    users[1].move_in(5, token="secret")
    authenticate, move = mumble.commands[-2:]
    assert authenticate.cmd == PYMUMBLE_CMD_AUTHENTICATE
    assert authenticate.parameters == {
        "username": "user",
        "password": "password",
        "tokens": ["secret"],
        "opus": True,
    }
    assert mumble.tokens == []
    assert mumble.blocking[-2] is False
    assert move.cmd == PYMUMBLE_CMD_MOVE
    assert mumble.sent == []


def test_send_text_message():
    users, mumble, events = make_user()
    users[1].send_text_message("hello")
    cmd = last_command(mumble)
    assert cmd.cmd == PYMUMBLE_CMD_TEXTPRIVATEMESSAGE
    assert cmd.parameters == {"session": 1, "message": "hello"}


def test_send_text_message_image_too_big():
    users, mumble, events = make_user()
    mumble.max_image_length = 5
    with pytest.raises(ImageTooBigError):
        users[1].send_text_message("a" * 6)


def test_send_text_message_too_long():
    users, mumble, events = make_user()
    mumble.max_message_length = 5
    with pytest.raises(TextTooLongError):
        users[1].send_text_message("a" * 6)


def test_send_text_message_image_allowed():
    users, mumble, events = make_user()
    mumble.max_message_length = 5
    users[1].send_text_message('<img src="x">')
    assert last_command(mumble).parameters["message"] == '<img src="x">'


def test_kick_and_ban():
    users, mumble, events = make_user()
    users[1].kick()
    assert last_command(mumble).parameters == {"session": 1, "reason": "", "ban": False}
    users[1].ban("spam")
    assert last_command(mumble).parameters == {"session": 1, "reason": "spam", "ban": True}


def test_listening_channels():
    users, mumble, events = make_user()
    users[1].add_listening_channels(5)
    assert last_command(mumble).parameters == {"session": 1, "listening_channel_add": 5}
    users[1].remove_listening_channels(5)
    assert last_command(mumble).parameters == {"session": 1, "listening_channel_remove": 5}
