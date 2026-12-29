# -*- coding: utf-8 -*-
from threading import Lock
from typing import TYPE_CHECKING, Any, Optional

from pymumble_py3 import mumble_pb2
from pymumble_py3.acl import ACL
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_CHANNELCREATED,
    PYMUMBLE_CLBK_CHANNELREMOVED,
    PYMUMBLE_CLBK_CHANNELUPDATED,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError, UnknownChannelError
from pymumble_py3.messages import (
    CreateChannel,
    LinkChannel,
    MoveCmd,
    QueryACL,
    RemoveChannel,
    TextMessage,
    UnlinkChannel,
    UpdateChannel,
)

if TYPE_CHECKING:
    from pymumble_py3.callbacks import CallBacks
    from pymumble_py3.mumble import Mumble
    from pymumble_py3.users import User


class Channels(dict[int, "Channel"]):
    """
    Object that Stores all channels and their properties.
    """

    def __init__(self, mumble_object: "Mumble", callbacks: "CallBacks") -> None:
        self.mumble_object = mumble_object
        self.callbacks = callbacks

        self.lock = Lock()

    def update(self, message: mumble_pb2.ChannelState) -> None:  # type: ignore[override]  # takes a server message, not dict items
        """Update the channel information based on an incoming message"""
        self.lock.acquire()

        if message.channel_id not in self:  # create the channel
            self[message.channel_id] = Channel(self.mumble_object, message)
            self.callbacks(PYMUMBLE_CLBK_CHANNELCREATED, self[message.channel_id])
        else:  # update the channel
            actions = self[message.channel_id].update(message)
            self.callbacks(PYMUMBLE_CLBK_CHANNELUPDATED, self[message.channel_id], actions)

        self.lock.release()

    def remove(self, id: int) -> None:
        """Delete a channel when server signal the channel is removed"""
        self.lock.acquire()

        if id in self:
            channel = self[id]
            del self[id]
            self.callbacks(PYMUMBLE_CLBK_CHANNELREMOVED, channel)

        self.lock.release()

    def find_by_tree(self, tree: list[str]) -> "Channel":
        """Find a channel by its full path (a list with an element for each leaf)"""
        current = self[0]

        for name in tree:  # going up the tree
            found = False
            for subchannel in self.get_childs(current):
                if subchannel["name"] == name:
                    current = subchannel
                    found = True
                    break

            if not found:  # channel not found
                err = "Cannot find channel %s" % str(tree)
                raise UnknownChannelError(err)

        return current

    def get_childs(self, channel: "Channel") -> list["Channel"]:
        """Get the child channels of a channel in a list"""
        childs = list()

        for item in self.values():
            if item.get("parent") is not None and item["parent"] == channel["channel_id"]:
                childs.append(item)

        return childs

    def get_descendants(self, channel: "Channel") -> list[list["Channel"]]:
        """Get all the descendant of a channel, in nested lists"""

        def subtree(parent: "Channel") -> list["Channel"]:
            found: list["Channel"] = []
            for child in self.get_childs(parent):
                found.append(child)
                found.extend(subtree(child))
            return found

        return [[subchannel] + subtree(subchannel) for subchannel in self.get_childs(channel)]

    def get_tree(self, channel: "Channel") -> list["Channel"]:
        """Get the whole list of channels, in a multidimensional list"""
        tree: list["Channel"] = []

        current = channel

        while current["channel_id"] != 0:
            tree.insert(0, current)
            current = self[current["parent"]]

        tree.insert(0, self[0])

        return tree

    def find_by_name(self, name: str) -> "Channel":
        """Find a channel by name.  Stop on the first that match"""
        if name == "":
            return self[0]

        for obj in list(self.values()):
            if obj["name"] == name:
                return obj

        err = "Channel %s does not exists" % name
        raise UnknownChannelError(err)

    def new_channel(self, parent_id: int, name: str, temporary: bool = False) -> None:
        cmd = CreateChannel(parent_id, name, temporary)
        self.mumble_object.execute_command(cmd)

    def remove_channel(self, channel_id: int) -> None:
        cmd = RemoveChannel(channel_id)
        self.mumble_object.execute_command(cmd)

    def unlink_every_channel(self) -> None:
        """
        Unlink every channels in server.
        So there will be no channel linked to other channel.
        """
        for channel in list(self.values()):
            if "links" in channel:
                cmd = UnlinkChannel(
                    {"channel_id": channel["channel_id"], "remove_ids": channel["links"]}
                )
                self.mumble_object.execute_command(cmd)


class Channel(dict[str, Any]):  # server fields, mixed types
    """
    Stores information about one specific channel
    """

    def __init__(self, mumble_object: "Mumble", message: mumble_pb2.ChannelState) -> None:
        self.mumble_object = mumble_object
        self["channel_id"] = message.channel_id
        self.acl = ACL(mumble_object=mumble_object, channel_id=self["channel_id"])
        self.update(message)

    def get_users(self) -> list["User"]:
        users: list["User"] = []
        for user in list(self.mumble_object.users.values()):
            if user["channel_id"] == self["channel_id"]:
                users.append(user)
        return users

    def update(self, message: mumble_pb2.ChannelState) -> dict[str, object]:  # type: ignore[override]  # takes a server message
        """Update a channel based on an incoming message"""
        actions: dict[str, object] = {}

        for field, value in message.ListFields():
            if field.name in ("session", "actor", "description_hash"):
                continue
            actions.update(self.update_field(field.name, value))

        if message.HasField("description_hash"):
            actions.update(self.update_field("description_hash", message.description_hash))
            if message.HasField("description"):
                self.mumble_object.blobs[message.description_hash] = message.description
            else:
                self.mumble_object.blobs.get_channel_description(message.description_hash)

        return actions  # return a dict with updates performed, useful for the callback functions

    def update_acl(self, message: mumble_pb2.ACL) -> None:
        self.acl.update(message)

    def get_id(self) -> int:
        return self["channel_id"]

    def update_field(self, name: str, field: object) -> dict[str, object]:
        """Update one value"""
        actions: dict[str, object] = {}
        if name not in self or self[name] != field:
            self[name] = field
            actions[name] = field

        return actions  # return a dict with updates performed, useful for the callback functions

    def get_property(self, property: str) -> object:
        if property in self:
            return self[property]
        else:
            return None

    def move_in(self, session: Optional[int] = None) -> None:
        """Ask to move a session in a specific channel.  By default move pymumble own session"""
        if session is None:
            session = self.mumble_object.users.myself_session

        cmd = MoveCmd(session, self["channel_id"])
        self.mumble_object.execute_command(cmd)

    def remove(self) -> None:
        cmd = RemoveChannel(self["channel_id"])
        self.mumble_object.execute_command(cmd)

    def send_text_message(self, message: str) -> None:
        """Send a text message to the channel."""

        # TODO: This check should be done inside execute_command()
        # However, this is currently not possible because execute_command() does
        # not actually execute the command.
        if len(message) > self.mumble_object.get_max_image_length() != 0:
            raise ImageTooBigError(self.mumble_object.get_max_image_length())

        if not ("<img" in message and "src" in message):
            if len(message) > self.mumble_object.get_max_message_length() != 0:
                raise TextTooLongError(self.mumble_object.get_max_message_length())

        session = self.mumble_object.users.myself_session

        cmd = TextMessage(session, self["channel_id"], message)
        self.mumble_object.execute_command(cmd)

    def link(self, channel_id: int) -> None:
        """Link selected channel with other channel"""
        cmd = LinkChannel({"channel_id": self["channel_id"], "add_id": channel_id})
        self.mumble_object.execute_command(cmd)

    def unlink(self, channel_id: int) -> None:
        """Unlink one channel which is linked to a specific channel."""
        cmd = UnlinkChannel({"channel_id": self["channel_id"], "remove_ids": [channel_id]})
        self.mumble_object.execute_command(cmd)

    def unlink_all(self) -> None:
        """Unlink all channels which is linked to a specific channel."""
        if "links" in self:
            cmd = UnlinkChannel({"channel_id": self["channel_id"], "remove_ids": self["links"]})
            self.mumble_object.execute_command(cmd)

    def rename_channel(self, name: str) -> None:
        params = {"channel_id": self["channel_id"], "name": name}
        cmd = UpdateChannel(params)
        self.mumble_object.execute_command(cmd)

    def move_channel(self, new_parent_id: int) -> None:
        params = {"channel_id": self["channel_id"], "parent": new_parent_id}
        cmd = UpdateChannel(params)
        self.mumble_object.execute_command(cmd)

    def set_channel_position(self, position: int) -> None:
        params = {"channel_id": self["channel_id"], "position": position}
        cmd = UpdateChannel(params)
        self.mumble_object.execute_command(cmd)

    def set_channel_max_users(self, max_users: int) -> None:
        params = {"channel_id": self["channel_id"], "max_users": max_users}
        cmd = UpdateChannel(params)
        self.mumble_object.execute_command(cmd)

    def set_channel_description(self, description: str) -> None:
        params = {"channel_id": self["channel_id"], "description": description}
        cmd = UpdateChannel(params)
        self.mumble_object.execute_command(cmd)

    def request_acl(self) -> None:
        cmd = QueryACL(self["channel_id"])
        self.mumble_object.execute_command(cmd)
