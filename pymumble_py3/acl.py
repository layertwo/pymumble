# -*- coding: utf-8 -*-
import time
from threading import Event, Lock
from typing import TYPE_CHECKING, Optional

from pymumble_py3 import mumble_pb2
from pymumble_py3.constants import MessageType
from pymumble_py3.errors import ACLChanGroupNotExist
from pymumble_py3.messages import Cmd

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble

ACL_TIMEOUT = 4  # seconds to wait for the server to answer an ACL request


class ACL:
    def __init__(self, mumble_object: "Mumble", channel_id: int) -> None:
        self.mumble_object = mumble_object
        self.channel_id = channel_id  # channel id attached to the ACLS
        self.inherit_acls = False
        self.groups: dict[str, ChanGroup] = {}
        self.acls: dict[tuple[str, int], ChanACL] = {}
        self.lock = Lock()
        self.groups_updated = Event()

    def update(self, message: mumble_pb2.ACL) -> None:
        with self.lock:
            self.inherit_acls = bool(message.inherit_acls)
            for msg_group in message.groups:
                if msg_group.name in self.groups:
                    self.groups[msg_group.name].update(msg_group)
                else:
                    self.groups[msg_group.name] = ChanGroup()
                    self.groups[msg_group.name].update(msg_group)
            for msg_acl in message.acls:
                key = (msg_acl.group, msg_acl.user_id)  # user rules have no group, key them too
                if key in self.acls:
                    self.acls[key].update(msg_acl)
                else:
                    self.acls[key] = ChanACL()
                    self.acls[key].update(msg_acl)
            self.groups_updated.set()

    def request_group_update(self, group_name: str) -> None:
        if group_name not in self.groups:
            self.groups_updated.clear()
            self.mumble_object.channels[self.channel_id].request_acl()
            deadline = time.monotonic() + ACL_TIMEOUT
            while group_name not in self.groups:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ACLChanGroupNotExist(group_name)
                self.groups_updated.wait(remaining)

    def add_user(self, group_name: str, user_id: int) -> None:
        self.request_group_update(group_name)
        if user_id not in self.groups[group_name].add:
            self.groups[group_name].add.append(user_id)
            self.send_update()

    def del_user(self, group_name: str, user_id: int) -> None:
        self.request_group_update(group_name)
        self.groups[group_name].add.remove(user_id)
        self.send_update()

    def add_remove_user(self, group_name: str, user_id: int) -> None:
        self.request_group_update(group_name)
        if user_id not in self.groups[group_name].remove:
            self.groups[group_name].remove.append(user_id)
            self.send_update()

    def del_remove_user(self, group_name: str, user_id: int) -> None:
        self.request_group_update(group_name)
        self.groups[group_name].remove.remove(user_id)
        self.send_update()

    def send_update(self) -> None:
        groups = [
            mumble_pb2.ACL.ChanGroup(
                name=group.name,
                inherited=group.inherited,
                inherit=group.inherit,
                inheritable=group.inheritable,
                add=group.add,
                remove=group.remove,
            )
            for group in self.groups.values()
        ]
        acls = [mumble_pb2.ACL.ChanACL(**vars(acl)) for acl in self.acls.values()]
        message = mumble_pb2.ACL(
            channel_id=self.channel_id,
            inherit_acls=self.inherit_acls,
            groups=groups,
            acls=[acl for acl in acls if not acl.inherited],  # unset reads as inherited
            query=False,
        )
        self.mumble_object.execute_command(Cmd(MessageType.ACL, message))


class ChanGroup:
    """Object that stores and update all ChanGroups ACL"""

    def __init__(self) -> None:
        self.name: Optional[str] = None
        self.acl: Optional[object] = None
        self.inherited: Optional[bool] = None
        self.inherit: Optional[bool] = None
        self.inheritable: Optional[bool] = None
        self.add: list[int] = []
        self.remove: list[int] = []
        self.inherited_members: list[int] = []

    def update(self, message: mumble_pb2.ACL.ChanGroup) -> None:
        """Update a ACL information, based on the incoming message"""
        self.name = str(message.name)

        if message.HasField("inherit"):
            self.inherit = bool(message.inherit)
        if message.HasField("inherited"):
            self.inherited = bool(message.inherited)
        if message.HasField("inheritable"):
            self.inheritable = bool(message.inheritable)

        self.add = [int(user) for user in message.add]
        self.remove = [int(user) for user in message.remove]
        self.inherited_members = [int(user) for user in message.inherited_members]


class ChanACL:
    """Object that stores and update all ChanACL ACL"""

    def __init__(self) -> None:
        self.apply_here: Optional[bool] = None
        self.apply_subs: Optional[bool] = None
        self.inherited: Optional[bool] = None
        self.user_id: Optional[int] = None
        self.group: Optional[str] = None
        self.grant: Optional[int] = None
        self.deny: Optional[int] = None

    def update(self, message: mumble_pb2.ACL.ChanACL) -> None:
        """Update a ACL information, based on the incoming message"""
        if message.HasField("apply_here"):
            self.apply_here = bool(message.apply_here)
        if message.HasField("apply_subs"):
            self.apply_subs = bool(message.apply_subs)
        if message.HasField("inherited"):
            self.inherited = bool(message.inherited)
        if message.HasField("user_id"):
            self.user_id = int(message.user_id)
        if message.HasField("group"):
            self.group = str(message.group)
        if message.HasField("grant"):
            self.grant = int(message.grant)
        if message.HasField("deny"):
            self.deny = int(message.deny)
