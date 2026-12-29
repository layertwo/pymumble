from types import SimpleNamespace

import pytest

from conftest import FakeMumble
from pymumble_py3.channels import Channel, Channels
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_CHANNELCREATED,
    PYMUMBLE_CLBK_CHANNELREMOVED,
    PYMUMBLE_CLBK_CHANNELUPDATED,
    PYMUMBLE_CMD_UNLINKCHANNEL,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError, UnknownChannelError
from pymumble_py3.mumble_pb2 import ACL as ACLMessage
from pymumble_py3.mumble_pb2 import ChannelState


def make_channels():
    mumble = FakeMumble()
    events = []
    channels = Channels(mumble, lambda name, *args: events.append((name, args)))
    mumble.channels = channels
    return channels, mumble, events


def build_tree(channels):
    channels.update(ChannelState(channel_id=0, name="Root"))
    channels.update(ChannelState(channel_id=1, parent=0, name="A"))
    channels.update(ChannelState(channel_id=2, parent=1, name="B"))


def test_update_creates_and_updates():
    channels, mumble, events = make_channels()
    channels.update(ChannelState(channel_id=1, name="A"))
    assert channels[1]["name"] == "A"
    assert events[0][0] == PYMUMBLE_CLBK_CHANNELCREATED

    channels.update(ChannelState(channel_id=1, name="B"))
    assert channels[1]["name"] == "B"
    assert events[-1][0] == PYMUMBLE_CLBK_CHANNELUPDATED
    assert events[-1][1][1] == {"name": "B"}


def test_remove():
    channels, mumble, events = make_channels()
    channels.update(ChannelState(channel_id=1, name="A"))
    channels.remove(1)
    assert 1 not in channels
    assert events[-1][0] == PYMUMBLE_CLBK_CHANNELREMOVED

    channels.remove(1)


def test_find_by_tree():
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert channels.find_by_tree(["A", "B"])["name"] == "B"


def test_find_by_tree_unknown():
    channels, mumble, events = make_channels()
    build_tree(channels)
    with pytest.raises(UnknownChannelError):
        channels.find_by_tree(["A", "Z"])


def test_find_by_tree_non_iterable():
    channels, mumble, events = make_channels()
    build_tree(channels)
    with pytest.raises(TypeError):
        channels.find_by_tree(5)


def test_get_childs_and_descendants():
    channels, mumble, events = make_channels()
    build_tree(channels)
    channels.update(ChannelState(channel_id=3, parent=2, name="C"))
    assert [c["name"] for c in channels.get_childs(channels[0])] == ["A"]
    assert [[c["name"] for c in level] for level in channels.get_descendants(channels[0])] == [
        ["A", "B", "C"]
    ]
    assert [[c["name"] for c in level] for level in channels.get_descendants(channels[1])] == [
        ["B", "C"]
    ]


def test_get_tree():
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert [c["channel_id"] for c in channels.get_tree(channels[2])] == [0, 1, 2]
    assert [c["channel_id"] for c in channels.get_tree(channels[0])] == [0]


def test_find_by_name():
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert channels.find_by_name("") is channels[0]
    assert channels.find_by_name("B") is channels[2]
    with pytest.raises(UnknownChannelError):
        channels.find_by_name("nope")


def test_new_and_remove_channel():
    channels, mumble, events = make_channels()
    channels.new_channel(0, "new")
    assert mumble.commands[-1].parameters == {"parent": 0, "name": "new", "temporary": False}
    channels.remove_channel(1)
    assert mumble.commands[-1].parameters == {"channel_id": 1}


def test_unlink_every_channel():
    channels, mumble, events = make_channels()
    build_tree(channels)
    channels.update(ChannelState(channel_id=3, parent=0, name="C", links=[1]))
    channels.unlink_every_channel()
    cmd = mumble.commands[-1]
    assert cmd.parameters == {"channel_id": 3, "remove_ids": [1]}


def make_channel():
    mumble = FakeMumble()
    mumble.users = SimpleNamespace(myself_session=2)
    return Channel(mumble, ChannelState(channel_id=1, parent=0, name="A")), mumble


def test_channel_get_users():
    channel, mumble = make_channel()
    mumble.users = SimpleNamespace(values=lambda: [{"channel_id": 1}, {"channel_id": 2}])
    assert channel.get_users() == [{"channel_id": 1}]


def test_channel_update_description():
    mumble = FakeMumble()
    channel = Channel(mumble, ChannelState(channel_id=1))
    actions = channel.update(
        ChannelState(channel_id=1, description="text", description_hash=b"hash")
    )
    assert mumble.blobs[b"hash"] == "text"
    assert actions["description_hash"] == b"hash"

    channel.update(ChannelState(channel_id=1, description_hash=b"other"))
    assert ("description", b"other") in mumble.blobs.requested


def test_channel_update_acl():
    channel, mumble = make_channel()
    message = ACLMessage(channel_id=1, inherit_acls=False)
    channel.update_acl(message)
    assert channel.acl.inherit_acls is False


def test_channel_getters():
    channel, mumble = make_channel()
    assert channel.get_id() == 1
    assert channel.get_property("name") == "A"
    assert channel.get_property("missing") is None


def test_channel_move_in():
    channel, mumble = make_channel()
    channel.move_in()
    assert mumble.commands[-1].parameters == {"session": 2, "channel_id": 1}
    channel.move_in(5)
    assert mumble.commands[-1].parameters == {"session": 5, "channel_id": 1}


def test_channel_remove():
    channel, mumble = make_channel()
    channel.remove()
    assert mumble.commands[-1].parameters == {"channel_id": 1}


def test_channel_send_text_message():
    channel, mumble = make_channel()
    channel.send_text_message("hello")
    assert mumble.commands[-1].parameters == {"session": 2, "channel_id": 1, "message": "hello"}


def test_channel_send_text_message_image_too_big():
    channel, mumble = make_channel()
    mumble.max_image_length = 5
    with pytest.raises(ImageTooBigError):
        channel.send_text_message("a" * 6)


def test_channel_send_text_message_too_long():
    channel, mumble = make_channel()
    mumble.max_message_length = 5
    with pytest.raises(TextTooLongError):
        channel.send_text_message("a" * 6)


def test_channel_send_text_message_image_allowed():
    channel, mumble = make_channel()
    mumble.max_message_length = 5
    channel.send_text_message('<img src="x">')
    assert mumble.commands[-1].parameters["message"] == '<img src="x">'


def test_channel_links():
    channel, mumble = make_channel()
    channel.link(2)
    assert mumble.commands[-1].parameters == {"channel_id": 1, "add_id": 2}
    channel.unlink(2)
    assert mumble.commands[-1].parameters == {"channel_id": 1, "remove_ids": [2]}
    channel.unlink_all()
    assert len([c for c in mumble.commands if c.cmd == PYMUMBLE_CMD_UNLINKCHANNEL]) == 1
    channel["links"] = [3]
    channel.unlink_all()
    assert mumble.commands[-1].parameters == {"channel_id": 1, "remove_ids": [3]}


def test_channel_updates():
    channel, mumble = make_channel()
    channel.rename_channel("B")
    assert mumble.commands[-1].parameters == {"channel_id": 1, "name": "B"}
    channel.move_channel(0)
    assert mumble.commands[-1].parameters == {"channel_id": 1, "parent": 0}
    channel.set_channel_position(3)
    assert mumble.commands[-1].parameters == {"channel_id": 1, "position": 3}
    channel.set_channel_max_users(4)
    assert mumble.commands[-1].parameters == {"channel_id": 1, "max_users": 4}
    channel.set_channel_description("description")
    assert mumble.commands[-1].parameters == {"channel_id": 1, "description": "description"}


def test_channel_request_acl():
    channel, mumble = make_channel()
    channel.request_acl()
    assert mumble.commands[-1].parameters == {"channel_id": 1}
