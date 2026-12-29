# -*- coding: utf-8 -*-
from collections.abc import Iterable
from threading import Lock
from typing import TYPE_CHECKING, Any, Optional

from pymumble_py3 import mumble_pb2
from pymumble_py3.acl import ACL
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_CHANNELCREATED,
    PYMUMBLE_CLBK_CHANNELREMOVED,
    PYMUMBLE_CLBK_CHANNELUPDATED,
    MessageType,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError, UnknownChannelError
from pymumble_py3.messages import Cmd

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
        with self.lock:
            if message.channel_id not in self:  # create the channel
                self[message.channel_id] = Channel(self.mumble_object, message)
                self._link_back(message.channel_id, self[message.channel_id].get("links", []))
                self.callbacks(PYMUMBLE_CLBK_CHANNELCREATED, self[message.channel_id])
            else:  # update the channel
                actions = self[message.channel_id].update(message)
                if "links" in actions:
                    self._link_back(message.channel_id, self[message.channel_id]["links"])
                self.callbacks(PYMUMBLE_CLBK_CHANNELUPDATED, self[message.channel_id], actions)

    def remove(self, id: int) -> None:
        """Delete a channel when server signal the channel is removed"""
        with self.lock:
            if id in self:
                channel = self[id]
                del self[id]
                self._link_back(id, [])
                self.callbacks(PYMUMBLE_CLBK_CHANNELREMOVED, channel)

    def _link_back(self, id: int, links: list[int]) -> None:
        """Links go both ways, but the server only announces them on the channel that changed"""
        for other in self.values():
            if other["channel_id"] in links:
                other.update_links(add=[id])
            else:
                other.update_links(remove=[id])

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
        message = mumble_pb2.ChannelState(parent=parent_id, name=name, temporary=temporary)
        self.mumble_object.execute_command(Cmd(MessageType.CHANNELSTATE, message))

    def remove_channel(self, channel_id: int) -> None:
        message = mumble_pb2.ChannelRemove(channel_id=channel_id)
        self.mumble_object.execute_command(Cmd(MessageType.CHANNELREMOVE, message))

    def unlink_every_channel(self) -> None:
        """
        Unlink every channels in server.
        So there will be no channel linked to other channel.
        """
        for channel in list(self.values()):
            channel.unlink_all()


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
            if not field.name.startswith("links"):
                actions.update(self.update_field(field.name, value))

        if message.links:  # the whole list
            actions.update(self.update_field("links", sorted(message.links)))
        actions.update(self.update_links(message.links_add, message.links_remove))

        # long content is announced by its hash alone, and sent without it when requested
        if message.HasField("description_hash") and not message.HasField("description"):
            self.pop("description", None)
            request = mumble_pb2.RequestBlob(channel_description=[self["channel_id"]])
            self.mumble_object.send_message(MessageType.REQUESTBLOB, request)

        return actions  # return a dict with updates performed, useful for the callback functions

    def update_links(
        self, add: Iterable[int] = (), remove: Iterable[int] = ()
    ) -> dict[str, object]:
        """Update the list of linked channels"""
        links = set(self.get("links", ()))
        changed = (links | set(add)) - set(remove)
        return self.update_field("links", sorted(changed)) if changed != links else {}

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

        message = mumble_pb2.UserState(session=session, channel_id=self["channel_id"])
        self.mumble_object.execute_command(Cmd(MessageType.USERSTATE, message))

    def remove(self) -> None:
        message = mumble_pb2.ChannelRemove(channel_id=self["channel_id"])
        self.mumble_object.execute_command(Cmd(MessageType.CHANNELREMOVE, message))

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

        text_message = mumble_pb2.TextMessage(
            session=[self.mumble_object.users.myself_session],
            channel_id=[self["channel_id"]],
            message=message,
        )
        self.mumble_object.execute_command(Cmd(MessageType.TEXTMESSAGE, text_message))

    def _send_state(self, **fields: Any) -> None:
        """Ask the server to change these ChannelState fields"""
        message = mumble_pb2.ChannelState(channel_id=self["channel_id"], **fields)
        self.mumble_object.execute_command(Cmd(MessageType.CHANNELSTATE, message))

    def link(self, channel_id: int) -> None:
        """Link selected channel with other channel"""
        self._send_state(links_add=[channel_id])

    def unlink(self, channel_id: int) -> None:
        """Unlink one channel which is linked to a specific channel."""
        self._send_state(links_remove=[channel_id])

    def unlink_all(self) -> None:
        """Unlink all channels which is linked to a specific channel."""
        if self.get("links"):
            self._send_state(links_remove=self["links"])

    def rename_channel(self, name: str) -> None:
        self._send_state(name=name)

    def move_channel(self, new_parent_id: int) -> None:
        self._send_state(parent=new_parent_id)

    def set_channel_position(self, position: int) -> None:
        self._send_state(position=position)

    def set_channel_max_users(self, max_users: int) -> None:
        self._send_state(max_users=max_users)

    def set_channel_description(self, description: str) -> None:
        self._send_state(description=description)

    def request_acl(self) -> None:
        message = mumble_pb2.ACL(channel_id=self["channel_id"], query=True)
        self.mumble_object.execute_command(Cmd(MessageType.ACL, message))
