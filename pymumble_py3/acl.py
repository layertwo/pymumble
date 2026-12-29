# -*- coding: utf-8 -*-
import threading
import time
from collections import deque
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any, Callable, Optional, TypeVar

from pymumble_py3 import mumble_pb2
from pymumble_py3.constants import MessageType
from pymumble_py3.errors import ACLChanGroupNotExist
from pymumble_py3.messages import Cmd

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble

ACL_TIMEOUT = 4  # seconds to wait for the server to answer an ACL request
ACL_RETRY = 1.1  # seconds between messages when the server drops them: it takes one per second

T = TypeVar("T")


class Worker:
    """
    Runs jobs one by one in a thread that ends when there are none left. ThreadPoolExecutor
    cannot replace it: it delays the end of the program, and refuses jobs after the main thread.
    """

    def __init__(self) -> None:
        self.jobs: deque[Callable[[], None]] = deque()
        self.running = False
        self.lock = threading.Lock()

    def submit(self, function: Callable[..., T], *args: Any, **kwargs: Any) -> "Future[T]":
        future: Future[T] = Future()

        def job() -> None:
            try:
                future.set_result(function(*args, **kwargs))
            except Exception as error:
                future.set_exception(error)

        with self.lock:
            self.jobs.append(job)
            if not self.running:
                threading.Thread(target=self._run, daemon=True).start()
                self.running = True
        return future

    def _run(self) -> None:
        while True:
            with self.lock:
                if not self.jobs:
                    self.running = False
                    return
                job = self.jobs.popleft()
            job()


class ACL:
    """
    The ACL of a channel. The server only takes it as a whole and does not tell when it changes,
    so each change starts from a new copy. They are made one by one in Mumble.acl_worker.
    """

    def __init__(self, mumble_object: "Mumble", channel_id: int) -> None:
        self.mumble_object = mumble_object
        self.worker = mumble_object.acl_worker  # another one means another connection
        self.channel_id = channel_id  # channel id attached to the ACLS
        self.inherit_acls = False
        self.groups: dict[str, ChanGroup] = {}
        self.acls: dict[tuple[str, int], ChanACL] = {}
        self.lock = threading.Lock()
        self.message = mumble_pb2.ACL(channel_id=channel_id)  # the last one received
        self.arrived = threading.Event()
        self.refused = False
        self.for_user = False  # whether the next answer is for a request of the user

    def update(self, message: mumble_pb2.ACL) -> bool:
        """Replace the ACL, return whether the user has asked for it"""
        with self.lock:
            self.inherit_acls = bool(message.inherit_acls)
            groups = {}
            for msg_group in message.groups:
                groups[msg_group.name] = ChanGroup()
                groups[msg_group.name].update(msg_group)
            self.groups = groups
            acls = {}
            for msg_acl in message.acls:
                key = (msg_acl.group, msg_acl.user_id)  # user rules have no group, key them too
                acls[key] = ChanACL()
                acls[key].update(msg_acl)
            self.acls = acls
            self.message = message
            for_user, self.for_user = self.for_user, False
        self.arrived.set()
        return for_user

    def request(self) -> None:
        """Ask for the ACL, without waiting for the answer"""
        request = self.worker.submit(self._fetch, "", for_user=True)
        request.add_done_callback(self._log_failure)

    def _fetch(self, group_name: str, for_user: bool = False) -> mumble_pb2.ACL:
        """Get the current ACL from the server"""
        deadline = time.monotonic() + ACL_TIMEOUT
        self.refused = False
        self.for_user = for_user
        query = mumble_pb2.ACL(channel_id=self.channel_id, query=True)
        retried = False
        while self.mumble_object.is_alive() and self.mumble_object.acl_worker is self.worker:
            self.arrived.clear()
            self.mumble_object.execute_command(Cmd(MessageType.ACL, query))
            if self.arrived.wait(ACL_RETRY):
                if retried:  # the server would drop the next message too
                    time.sleep(ACL_RETRY)
                return self.message
            # the refusal may be for something else, so an answer comes first
            if self.refused or time.monotonic() > deadline:
                break
            retried = True
        raise ACLChanGroupNotExist(group_name)

    def _fetch_group(self, group_name: str) -> tuple[mumble_pb2.ACL, mumble_pb2.ACL.ChanGroup]:
        message = mumble_pb2.ACL()
        message.CopyFrom(self._fetch(group_name))
        for group in message.groups:
            if group.name == group_name:
                return message, group
        raise ACLChanGroupNotExist(group_name)

    def _edit(self, group_name: str, members: str, user_id: int, present: bool) -> None:
        """Add or remove a member, until the server confirms it"""
        message, group = self._fetch_group(group_name)
        if present and user_id in getattr(group, members):
            return
        for _ in range(3):
            if present:
                getattr(group, members).append(user_id)
            else:
                getattr(group, members).remove(user_id)
            self._send(message)
            message, group = self._fetch_group(group_name)
            if (user_id in getattr(group, members)) == present:
                return
        raise ValueError("the server did not change user " + str(user_id) + " in " + group_name)

    def _send(self, message: mumble_pb2.ACL) -> None:
        """Send the ACL back without what comes from the parent channel"""
        own = mumble_pb2.ACL(
            channel_id=self.channel_id,
            inherit_acls=message.inherit_acls,
            groups=[
                group
                for group in message.groups
                if not (group.inherited and group.inherit and group.inheritable)
                or group.add
                or group.remove
            ],
            acls=[acl for acl in message.acls if not acl.inherited],
            query=False,
        )
        self.mumble_object.execute_command(Cmd(MessageType.ACL, own))

    def _in_callback(self) -> bool:
        return self.mumble_object.mumble_thread is threading.current_thread()

    def _change(self, group_name: str, members: str, user_id: int, present: bool) -> None:
        change = self.worker.submit(self._edit, group_name, members, user_id, present)
        if self._in_callback():  # the answers cannot arrive while we wait for them here
            change.add_done_callback(self._log_failure)
        else:
            change.result()

    def _log_failure(self, future: "Future[Any]") -> None:
        if error := future.exception():
            self.mumble_object.Log.error(
                "ACL request for channel %s failed: %r", self.channel_id, error
            )

    def request_group_update(self, group_name: str) -> None:
        """Wait for the ACL if the group is unknown"""
        if group_name not in self.groups:
            if self._in_callback():
                raise ACLChanGroupNotExist(group_name)
            self.worker.submit(self._fetch_group, group_name).result()

    def add_user(self, group_name: str, user_id: int) -> None:
        self._change(group_name, "add", user_id, True)

    def del_user(self, group_name: str, user_id: int) -> None:
        self._change(group_name, "add", user_id, False)

    def add_remove_user(self, group_name: str, user_id: int) -> None:
        self._change(group_name, "remove", user_id, True)

    def del_remove_user(self, group_name: str, user_id: int) -> None:
        self._change(group_name, "remove", user_id, False)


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
