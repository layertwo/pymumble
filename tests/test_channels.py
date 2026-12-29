from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from conftest import FakeMumble
from pymumble_py3 import acl
from pymumble_py3.channels import Channel, Channels
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_CHANNELCREATED,
    PYMUMBLE_CLBK_CHANNELREMOVED,
    PYMUMBLE_CLBK_CHANNELUPDATED,
    MessageType,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError, UnknownChannelError
from pymumble_py3.mumble_pb2 import ACL as ACLMessage
from pymumble_py3.mumble_pb2 import ChannelRemove, ChannelState, RequestBlob, TextMessage, UserState

if TYPE_CHECKING:
    from pymumble_py3.callbacks import CallBacks
    from pymumble_py3.mumble import Mumble


def make_channels() -> tuple[Channels, FakeMumble, list[Any]]:
    mumble = FakeMumble()
    events: list[Any] = []
    channels = Channels(
        cast("Mumble", mumble),
        cast("CallBacks", lambda name, *args: events.append((name, args))),
    )
    cast("Mumble", mumble).channels = channels
    return channels, mumble, events


def assert_state(mumble: FakeMumble, **fields: Any) -> None:
    assert mumble.last_command() == (MessageType.CHANNELSTATE, ChannelState(**fields))


def build_tree(channels: Channels) -> None:
    channels.update(ChannelState(channel_id=0, name="Root"))
    channels.update(ChannelState(channel_id=1, parent=0, name="A"))
    channels.update(ChannelState(channel_id=2, parent=1, name="B"))


def test_update_creates_and_updates() -> None:
    channels, mumble, events = make_channels()
    channels.update(ChannelState(channel_id=1, name="A"))
    assert channels[1]["name"] == "A"
    assert events[0][0] == PYMUMBLE_CLBK_CHANNELCREATED

    channels.update(ChannelState(channel_id=1, name="B"))
    assert channels[1]["name"] == "B"
    assert events[-1][0] == PYMUMBLE_CLBK_CHANNELUPDATED
    assert events[-1][1][1] == {"name": "B"}


def test_remove() -> None:
    channels, mumble, events = make_channels()
    channels.update(ChannelState(channel_id=1, name="A"))
    channels.remove(1)
    assert 1 not in channels
    assert events[-1][0] == PYMUMBLE_CLBK_CHANNELREMOVED

    channels.remove(1)


def test_find_by_tree() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert channels.find_by_tree(["A", "B"])["name"] == "B"


def test_find_by_tree_unknown() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    with pytest.raises(UnknownChannelError):
        channels.find_by_tree(["A", "Z"])


def test_find_by_tree_non_iterable() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    with pytest.raises(TypeError):
        channels.find_by_tree(5)  # type: ignore[arg-type]  # deliberately not a list


def test_get_childs_and_descendants() -> None:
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


def test_get_tree() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert [c["channel_id"] for c in channels.get_tree(channels[2])] == [0, 1, 2]
    assert [c["channel_id"] for c in channels.get_tree(channels[0])] == [0]


def test_find_by_name() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    assert channels.find_by_name("") is channels[0]
    assert channels.find_by_name("B") is channels[2]
    with pytest.raises(UnknownChannelError):
        channels.find_by_name("nope")


def test_new_and_remove_channel() -> None:
    channels, mumble, events = make_channels()
    channels.new_channel(0, "new")
    assert_state(mumble, parent=0, name="new", temporary=False)
    channels.remove_channel(1)
    assert mumble.last_command() == (MessageType.CHANNELREMOVE, ChannelRemove(channel_id=1))


def test_unlink_every_channel() -> None:
    channels, mumble, events = make_channels()
    build_tree(channels)
    channels.update(ChannelState(channel_id=3, parent=0, name="C", links=[1]))
    channels.unlink_every_channel()
    assert [command.message for command in mumble.commands] == [
        ChannelState(channel_id=1, links_remove=[3]),
        ChannelState(channel_id=3, links_remove=[1]),
    ]


def make_channel() -> tuple[Channel, FakeMumble]:
    mumble = FakeMumble()
    cast(Any, mumble).users = SimpleNamespace(myself_session=2)
    return Channel(cast("Mumble", mumble), ChannelState(channel_id=1, parent=0, name="A")), mumble


def test_channel_get_users() -> None:
    channel, mumble = make_channel()
    cast(Any, mumble).users = SimpleNamespace(values=lambda: [{"channel_id": 1}, {"channel_id": 2}])
    assert channel.get_users() == [{"channel_id": 1}]


def test_channel_update_short_description() -> None:
    # the server sends short content directly
    mumble = FakeMumble()
    channel = Channel(cast("Mumble", mumble), ChannelState(channel_id=1))
    actions = channel.update(ChannelState(channel_id=1, description="text"))
    assert actions == {"description": "text"}
    assert channel["description"] == "text"
    assert mumble.sent == []


def test_channel_update_long_description_is_requested() -> None:
    # the server announces long content by its hash, then sends it alone when asked
    mumble = FakeMumble()
    channel = Channel(cast("Mumble", mumble), ChannelState(channel_id=1, description="old"))
    actions = channel.update(ChannelState(channel_id=1, description_hash=b"hash"))
    assert actions == {"description_hash": b"hash"}
    assert channel.get_property("description") is None
    assert mumble.sent == [(MessageType.REQUESTBLOB, RequestBlob(channel_description=[1]))]

    actions = channel.update(ChannelState(channel_id=1, description="long"))
    assert actions == {"description": "long"}


def test_channel_update_description_with_its_hash() -> None:
    mumble = FakeMumble()
    message = ChannelState(channel_id=1, description="text", description_hash=b"hash")
    assert Channel(cast("Mumble", mumble), message)["description"] == "text"
    assert mumble.sent == []


def test_channel_update_acl() -> None:
    channel, mumble = make_channel()
    message = ACLMessage(channel_id=1, inherit_acls=False)
    channel.update_acl(message)
    assert channel.acl.inherit_acls is False


def test_channel_getters() -> None:
    channel, mumble = make_channel()
    assert channel.get_id() == 1
    assert channel.get_property("name") == "A"
    assert channel.get_property("missing") is None


def test_channel_move_in() -> None:
    channel, mumble = make_channel()
    channel.move_in()
    assert mumble.last_command() == (
        MessageType.USERSTATE,
        UserState(session=2, channel_id=1),
    )
    channel.move_in(5)
    assert mumble.last_command() == (
        MessageType.USERSTATE,
        UserState(session=5, channel_id=1),
    )


def test_channel_remove() -> None:
    channel, mumble = make_channel()
    channel.remove()
    assert mumble.last_command() == (MessageType.CHANNELREMOVE, ChannelRemove(channel_id=1))


def test_channel_send_text_message() -> None:
    channel, mumble = make_channel()
    channel.send_text_message("hello")
    assert mumble.last_command() == (
        MessageType.TEXTMESSAGE,
        TextMessage(session=[2], channel_id=[1], message="hello"),
    )


def test_channel_send_text_message_image_too_big() -> None:
    channel, mumble = make_channel()
    mumble.max_image_length = 5
    with pytest.raises(ImageTooBigError):
        channel.send_text_message("a" * 6)


def test_channel_send_text_message_too_long() -> None:
    channel, mumble = make_channel()
    mumble.max_message_length = 5
    with pytest.raises(TextTooLongError):
        channel.send_text_message("a" * 6)


def test_channel_send_text_message_image_allowed() -> None:
    channel, mumble = make_channel()
    mumble.max_message_length = 5
    channel.send_text_message('<img src="x">')
    assert mumble.last_command()[1].message == '<img src="x">'


def test_channels_links_follow_the_server() -> None:
    channels, mumble, events = make_channels()
    for channel_id in (1, 2, 3):
        channels.update(ChannelState(channel_id=channel_id, parent=0, name="C"))

    def links() -> list[object]:
        return [channels[channel_id].get("links", []) for channel_id in (1, 2, 3)]

    # changes are announced on one of the two linked channels
    channels.update(ChannelState(channel_id=1, links=[2]))
    assert links() == [[2], [1], []]
    channels.update(ChannelState(channel_id=3, links_add=[1]))
    assert links() == [[2, 3], [1], [1]]
    channels.update(ChannelState(channel_id=2, links_remove=[1]))
    assert links() == [[3], [], [1]]
    channels[2].unlink_all()
    assert not mumble.commands  # no links, nothing to send

    # the server ignores a request that names a removed channel
    channels.remove(3)
    assert channels[1]["links"] == []


def test_channel_update_links() -> None:
    channel = Channel(cast("Mumble", FakeMumble()), ChannelState(channel_id=1, links=[2]))
    actions = channel.update(ChannelState(channel_id=1, links_add=[3], links_remove=[2]))
    assert actions == {"links": [3]}
    assert "links_add" not in channel


def test_channel_links() -> None:
    channel, mumble = make_channel()
    channel.link(2)
    assert_state(mumble, channel_id=1, links_add=[2])
    channel.unlink(2)
    assert_state(mumble, channel_id=1, links_remove=[2])
    channel.unlink_all()
    assert len(mumble.commands) == 2  # no links, nothing to send
    channel["links"] = [3]
    channel.unlink_all()
    assert_state(mumble, channel_id=1, links_remove=[3])


def test_channel_updates() -> None:
    channel, mumble = make_channel()
    channel.rename_channel("B")
    assert_state(mumble, channel_id=1, name="B")
    channel.move_channel(0)
    assert_state(mumble, channel_id=1, parent=0)
    channel.set_channel_position(3)
    assert_state(mumble, channel_id=1, position=3)
    channel.set_channel_max_users(4)
    assert_state(mumble, channel_id=1, max_users=4)
    channel.set_channel_description("description")
    assert_state(mumble, channel_id=1, description="description")


def test_channel_request_acl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acl, "ACL_RETRY", 0)
    monkeypatch.setattr(acl, "ACL_TIMEOUT", 0)
    channel, mumble = make_channel()
    channel.request_acl()
    mumble.acl_worker.submit(int).result()  # after the request
    assert mumble.last_command() == (
        MessageType.ACL,
        ACLMessage(channel_id=1, query=True),
    )
