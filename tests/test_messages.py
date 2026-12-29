from pymumble_py3 import messages
from pymumble_py3.constants import (
    PYMUMBLE_CMD_LINKCHANNEL,
    PYMUMBLE_CMD_MODUSERSTATE,
    PYMUMBLE_CMD_MOVE,
    PYMUMBLE_CMD_QUERYACL,
    PYMUMBLE_CMD_REMOVEUSER,
    PYMUMBLE_CMD_TEXTMESSAGE,
    PYMUMBLE_CMD_TEXTPRIVATEMESSAGE,
    PYMUMBLE_CMD_UNLINKCHANNEL,
    PYMUMBLE_CMD_UPDATEACL,
    PYMUMBLE_CMD_UPDATECHANNEL,
    PYMUMBLE_MSG_TYPES_CHANNELREMOVE,
    PYMUMBLE_MSG_TYPES_CHANNELSTATE,
    PYMUMBLE_MSG_TYPES_VOICETARGET,
)


def test_move_cmd() -> None:
    cmd = messages.MoveCmd(1, 2)
    assert cmd.cmd == PYMUMBLE_CMD_MOVE
    assert cmd.parameters == {"session": 1, "channel_id": 2}


def test_text_message() -> None:
    cmd = messages.TextMessage(1, 2, "hello")
    assert cmd.cmd == PYMUMBLE_CMD_TEXTMESSAGE
    assert cmd.parameters == {"session": 1, "channel_id": 2, "message": "hello"}


def test_text_private_message() -> None:
    cmd = messages.TextPrivateMessage(1, "hello")
    assert cmd.cmd == PYMUMBLE_CMD_TEXTPRIVATEMESSAGE
    assert cmd.parameters == {"session": 1, "message": "hello"}


def test_mod_user_state() -> None:
    cmd = messages.ModUserState(1, {"mute": True})
    assert cmd.cmd == PYMUMBLE_CMD_MODUSERSTATE
    assert cmd.parameters == {"mute": True}


def test_remove_user() -> None:
    cmd = messages.RemoveUser(1, {"ban": False})
    assert cmd.cmd == PYMUMBLE_CMD_REMOVEUSER
    assert cmd.parameters == {"ban": False}


def test_create_channel() -> None:
    cmd = messages.CreateChannel(0, "name", True)
    assert cmd.cmd == PYMUMBLE_MSG_TYPES_CHANNELSTATE
    assert cmd.parameters == {"parent": 0, "name": "name", "temporary": True}


def test_remove_channel() -> None:
    cmd = messages.RemoveChannel(1)
    assert cmd.cmd == PYMUMBLE_MSG_TYPES_CHANNELREMOVE
    assert cmd.parameters == {"channel_id": 1}


def test_update_channel() -> None:
    cmd = messages.UpdateChannel({"channel_id": 1})
    assert cmd.cmd == PYMUMBLE_CMD_UPDATECHANNEL
    assert cmd.parameters == {"channel_id": 1}


def test_voice_target() -> None:
    cmd = messages.VoiceTarget(1, [2])
    assert cmd.cmd == PYMUMBLE_MSG_TYPES_VOICETARGET
    assert cmd.parameters == {"id": 1, "targets": [2]}


def test_link_channel() -> None:
    cmd = messages.LinkChannel({"channel_id": 1, "add_id": 2})
    assert cmd.cmd == PYMUMBLE_CMD_LINKCHANNEL
    assert cmd.parameters == {"channel_id": 1, "add_id": 2}


def test_unlink_channel() -> None:
    cmd = messages.UnlinkChannel({"channel_id": 1})
    assert cmd.cmd == PYMUMBLE_CMD_UNLINKCHANNEL
    assert cmd.parameters == {"channel_id": 1}


def test_query_acl() -> None:
    cmd = messages.QueryACL(1)
    assert cmd.cmd == PYMUMBLE_CMD_QUERYACL
    assert cmd.parameters == {"channel_id": 1}


def test_update_acl() -> None:
    cmd = messages.UpdateACL(1, True, [], [])
    assert cmd.cmd == PYMUMBLE_CMD_UPDATEACL
    assert cmd.parameters == {
        "channel_id": 1,
        "inherit_acls": True,
        "chan_group": [],
        "chan_acl": [],
    }
