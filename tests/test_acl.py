import threading
import time
from typing import TYPE_CHECKING, Any, Callable, cast
from unittest.mock import MagicMock

import pytest

from conftest import FakeMumble
from pymumble_py3 import acl as acl_module
from pymumble_py3.acl import ACL, ChanACL, ChanGroup, Worker
from pymumble_py3.errors import ACLChanGroupNotExist
from pymumble_py3.mumble_pb2 import ACL as ACLMessage

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


class AclServer(FakeMumble):
    """Keeps the ACL of channel 7 like a server, which may drop messages"""

    def __init__(self) -> None:
        super().__init__()
        self.Log: Any = MagicMock()
        self.state = ACLMessage(channel_id=7)
        self.acl = ACL(cast("Mumble", self), channel_id=7)
        self.log: list[str] = []
        self.dropped: list[int] = []  # numbers of the messages to drop
        self.before: Callable[[int], None] = lambda number: None
        self.alive = True
        self.for_user: list[bool] = []  # which answers PYMUMBLE_CLBK_ACLRECEIVED is called for

    def is_alive(self) -> bool:
        return self.alive

    def execute_command(self, cmd: Any, blocking: bool = True) -> None:
        super().execute_command(cmd, blocking)
        number = len(self.log)
        self.log.append("query" if cmd.message.query else "set")
        self.before(number)
        if number in self.dropped:
            return
        if cmd.message.query:
            assert cmd.message == ACLMessage(channel_id=7, query=True)
            answer = ACLMessage.FromString(self.state.SerializeToString())
            self.for_user.append(self.acl.update(answer))
        else:
            self.state.CopyFrom(cmd.message)
            self.state.ClearField("query")


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> AclServer:
    monkeypatch.setattr(acl_module, "ACL_RETRY", 0.01)
    monkeypatch.setattr(acl_module, "ACL_TIMEOUT", 0.5)  # a busy computer may pause the thread
    return AclServer()


def make_acl() -> tuple[ACL, FakeMumble, None]:
    mumble = FakeMumble()
    return ACL(cast("Mumble", mumble), channel_id=7), mumble, None


def set_state(server: AclServer, **fields: Any) -> None:
    server.state = ACLMessage(channel_id=7, **fields)


def members(server: AclServer, name: str = "dj") -> tuple[list[int], list[int]]:
    (group,) = (group for group in server.state.groups if group.name == name)
    return list(group.add), list(group.remove)


def test_update_creates_groups_and_acls() -> None:
    acl, _, _ = make_acl()
    message = ACLMessage()
    message.channel_id = 7
    group = message.groups.add()
    group.name = "admin"
    group.inherit = True
    group.inherited = False
    group.inheritable = True
    group.add.extend([1, 2])
    group.remove.extend([3])
    group.inherited_members.extend([4])
    entry = message.acls.add()
    entry.group = "admin"
    entry.apply_here = True
    entry.apply_subs = False
    entry.inherited = True
    entry.user_id = 5
    entry.grant = 6
    entry.deny = 7

    acl.update(message)

    assert acl.inherit_acls
    assert acl.groups["admin"].add == [1, 2]
    assert acl.groups["admin"].remove == [3]
    assert acl.groups["admin"].inherited_members == [4]
    assert acl.groups["admin"].inherit is True
    assert acl.groups["admin"].inherited is False
    assert acl.groups["admin"].inheritable is True
    assert acl.acls[("admin", 5)].apply_here is True
    assert acl.acls[("admin", 5)].apply_subs is False
    assert acl.acls[("admin", 5)].inherited is True
    assert acl.acls[("admin", 5)].user_id == 5
    assert acl.acls[("admin", 5)].grant == 6
    assert acl.acls[("admin", 5)].deny == 7


def test_update_keeps_user_acls_separate() -> None:
    acl, _, _ = make_acl()
    message = ACLMessage()
    message.channel_id = 7
    for user_id, grant in ((5, 6), (6, 7)):
        entry = message.acls.add()
        entry.user_id = user_id
        entry.grant = grant

    acl.update(message)

    assert len(acl.acls) == 2
    assert acl.acls[("", 5)].grant == 6
    assert acl.acls[("", 6)].grant == 7


def test_update_replaces_group_members() -> None:
    acl, _, _ = make_acl()
    message = ACLMessage()
    message.channel_id = 7
    group = message.groups.add()
    group.name = "admin"
    group.add.extend([1, 2])
    group.remove.extend([3])
    group.inherited_members.extend([4])

    acl.update(message)
    acl.update(message)  # the server resends the full state, not a delta

    assert acl.groups["admin"].add == [1, 2]
    assert acl.groups["admin"].remove == [3]
    assert acl.groups["admin"].inherited_members == [4]


def test_update_forgets_what_was_removed() -> None:
    acl, _, _ = make_acl()
    acl.update(ACLMessage(channel_id=7, groups=[{"name": "old"}], acls=[{"group": "old"}]))
    acl.update(ACLMessage(channel_id=7, groups=[{"name": "new"}]))
    assert list(acl.groups) == ["new"]
    assert acl.acls == {}


def test_update_existing_groups_and_acls() -> None:
    acl, _, _ = make_acl()
    message = ACLMessage()
    message.channel_id = 7
    message.groups.add(name="admin")
    message.acls.add(group="admin")
    acl.update(message)

    assert acl.groups["admin"].inherit is None
    assert acl.acls[("admin", 0)].grant is None


def test_chan_group_empty_update() -> None:
    group = ChanGroup()
    group.update(ACLMessage.ChanGroup(name="empty"))
    assert group.name == "empty"
    assert group.inherit is None
    assert group.add == []


def test_chan_acl_empty_update() -> None:
    entry = ChanACL()
    entry.update(ACLMessage.ChanACL())
    assert entry.apply_here is None
    assert entry.group is None


def test_request_group_update(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.acl.request_group_update("dj")
    assert "dj" in server.acl.groups
    server.acl.request_group_update("dj")
    assert server.log == ["query"]
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.request_group_update("unknown")


def test_request_group_update_in_a_callback(server: AclServer) -> None:
    server.mumble_thread = threading.current_thread()
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.request_group_update("dj")
    assert server.log == []


def test_change_members(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj", "add": [2]}, {"name": "other", "add": [3]}])
    server.acl.add_user("dj", 1)
    assert members(server) == ([2, 1], [])
    assert server.acl.groups["dj"].add == [2, 1]
    server.acl.del_user("dj", 2)
    server.acl.add_remove_user("dj", 5)
    assert members(server) == ([1], [5])
    server.acl.del_remove_user("dj", 5)
    assert members(server) == ([1], [])
    assert members(server, "other") == ([3], [])


def test_nothing_to_change(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj", "add": [1]}])
    server.acl.add_user("dj", 1)
    with pytest.raises(ValueError):
        server.acl.del_user("dj", 2)
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.add_user("unknown", 1)
    assert "set" not in server.log


@pytest.mark.parametrize("user_id", [None, "1", -1])
def test_invalid_user_id(server: AclServer, user_id: Any) -> None:
    set_state(server, groups=[{"name": "dj"}])
    with pytest.raises((TypeError, ValueError)):
        server.acl.add_user("dj", user_id)
    assert "set" not in server.log


def test_change_keeps_what_others_changed(server: AclServer) -> None:
    rule = {"group": "all", "inherited": False, "grant": 1}
    set_state(server, groups=[{"name": "dj", "add": [5]}, {"name": "old"}], acls=[rule])
    server.acl.request_group_update("dj")
    set_state(server, groups=[{"name": "dj"}])
    server.acl.add_user("dj", 1)
    assert server.state == ACLMessage(
        channel_id=7, inherit_acls=True, groups=[ACLMessage.ChanGroup(name="dj", add=[1])]
    )


def test_change_keeps_every_rule_in_order(server: AclServer) -> None:
    rules: list[dict[str, Any]] = [
        {"group": "all", "inherited": False, "apply_subs": False, "deny": 4},
        {"user_id": 3, "inherited": False, "grant": 2},
        {"group": "all", "inherited": False, "apply_here": False, "grant": 8},
    ]
    from_parent = {"group": "all", "inherited": True, "grant": 1}
    set_state(server, groups=[{"name": "dj"}], acls=[from_parent, *rules], inherit_acls=False)
    server.acl.add_user("dj", 1)
    assert list(server.state.acls) == [ACLMessage.ChanACL(**rule) for rule in rules]
    assert server.state.inherit_acls is False


def test_change_keeps_groups_but_not_those_of_the_parent(server: AclServer) -> None:
    own: list[ACLMessage.ChanGroup] = [
        ACLMessage.ChanGroup(name=name, inherited=inherited, inherit=inherit, inheritable=able)
        for name, inherited, inherit, able in (
            ("own", False, True, True),
            ("no inherit", True, False, True),
            ("not inheritable", True, True, False),
            ("added", True, True, True),
            ("removed", True, True, True),
        )
    ]
    own[3].add.append(4)
    own[4].remove.append(4)
    parent = ACLMessage.ChanGroup(name="parent", inherited=True, inherit=True, inheritable=True)
    set_state(server, groups=[parent, *own])
    server.acl.add_user("own", 1)
    own[0].add.append(1)
    assert list(server.state.groups) == own


@pytest.mark.parametrize("dropped", [[0], [1], [2], [0, 1, 2], [1, 4]])
def test_dropped_messages_are_sent_again(server: AclServer, dropped: list[int]) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.dropped = dropped
    server.acl.add_user("dj", 1)
    assert members(server) == ([1], [])


@pytest.mark.parametrize("used", [0, 3, 4, 5])
def test_changes_at_the_default_message_limit(
    server: AclServer, monkeypatch: pytest.MonkeyPatch, used: int
) -> None:
    """The limiter of the server, 50 times faster: a burst of 5, then one message per second"""
    monkeypatch.undo()
    monkeypatch.setattr(acl_module, "ACL_RETRY", acl_module.ACL_RETRY / 50)
    set_state(server, groups=[{"name": "dj"}])
    last = time.monotonic()

    def limit(number: int) -> None:
        nonlocal used, last
        if drained := int((time.monotonic() - last) * 50):  # loses the rest, like the server
            last = time.monotonic()
            used = max(0, used - drained)
        if used == 5:
            server.dropped.append(number)
        else:
            used += 1

    server.before = limit
    for user_id in range(4):
        start = len(server.log)
        server.acl.add_user("dj", user_id)
        assert len(server.log) - start <= 7
    assert members(server) == ([0, 1, 2, 3], [])


def test_dropped_change_keeps_what_others_changed(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.dropped = [1]

    def other_admin(number: int) -> None:
        if number == 2:
            set_state(server, groups=[{"name": "dj", "add": [42]}])

    server.before = other_admin
    server.acl.add_user("dj", 1)
    assert members(server) == ([42, 1], [])


def test_removal_is_made_although_the_confirmation_fails(server: AclServer) -> None:
    """The first copy after the change is an old one that came late"""
    set_state(server, groups=[{"name": "dj", "inherited": False, "add": [1]}])

    def late(number: int) -> None:
        if number == 2:
            server.dropped = [2]
            server.acl.update(
                ACLMessage(channel_id=7, groups=[{"name": "dj", "inherited": False, "add": [1]}])
            )

    server.before = late
    server.acl.del_user("dj", 1)
    assert members(server) == ([], [])


def test_user_unknown_to_the_server(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])

    def reject(number: int) -> None:
        set_state(server, groups=[{"name": "dj"}])

    server.before = reject
    with pytest.raises(ValueError):
        server.acl.add_user("dj", 99)
    assert server.log.count("set") == 3


@pytest.mark.parametrize("dropped", [[], [0], [0, 1, 3]])
def test_only_requests_of_the_user_are_reported(server: AclServer, dropped: list[int]) -> None:
    """A callback that changes the ACL would otherwise be called again and again"""
    set_state(server, groups=[{"name": "dj"}])
    server.dropped = dropped
    server.acl.request()
    server.acl.add_user("dj", 1)
    server.acl.add_user("dj", 2)
    assert server.for_user[0] is True
    assert not any(server.for_user[1:])


def test_unanswered_request_does_not_affect_changes(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.dropped = list(range(1000))
    server.acl.request()
    server.acl_worker.submit(server.dropped.clear).result()
    server.acl.add_user("dj", 1)
    assert not any(server.for_user)


def test_no_answer(server: AclServer) -> None:
    server.dropped = list(range(1000))
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.add_user("dj", 1)
    assert len(server.log) > 2


def test_refused(server: AclServer) -> None:
    server.dropped = list(range(1000))
    server.before = lambda number: setattr(server.acl, "refused", True)
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.add_user("dj", 1)
    assert server.log == ["query"]


def test_earlier_refusal(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.acl.refused = True
    server.dropped = [0]
    server.acl.add_user("dj", 1)
    assert members(server) == ([1], [])


def test_refusal_of_something_else(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    server.before = lambda number: setattr(server.acl, "refused", True)
    server.acl.add_user("dj", 1)
    assert members(server) == ([1], [])


def test_connection_ended(server: AclServer) -> None:
    server.alive = False
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.add_user("dj", 1)
    assert server.log == []


def test_connection_replaced(server: AclServer) -> None:
    """The answers go to new objects, so waiting would only delay their requests"""
    server.acl_worker = Worker()
    with pytest.raises(ACLChanGroupNotExist):
        server.acl.add_user("dj", 1)
    assert server.log == []


def test_failed_request_is_logged(server: AclServer) -> None:
    server.execute_command = MagicMock(side_effect=TimeoutError)  # type: ignore[method-assign]
    server.acl.request()
    server.acl_worker.submit(int).result()
    server.Log.error.assert_called_once()


def test_worker_does_not_keep_the_program_running() -> None:
    worker = Worker()
    threads = [worker.submit(threading.current_thread).result() for _ in range(3)]
    assert all(thread.daemon for thread in threads)
    for thread in threads:
        thread.join(2)  # nothing left to do
        assert not thread.is_alive()


def test_changes_in_a_callback(server: AclServer) -> None:
    """They do not wait, and are made in order"""
    set_state(server, groups=[{"name": "dj"}])
    server.mumble_thread = threading.current_thread()
    busy = threading.Event()
    server.acl_worker.submit(busy.wait, 2)
    server.acl.add_user("dj", 1)
    server.acl.add_user("dj", 2)
    server.acl.del_user("dj", 1)
    server.acl.add_user("unknown", 3)
    assert server.log == []
    busy.set()
    server.acl_worker.submit(int).result()  # after the changes
    assert members(server) == ([2], [])
    server.Log.error.assert_called_once()


def test_changes_from_several_threads(server: AclServer) -> None:
    set_state(server, groups=[{"name": "dj"}])
    threads = [threading.Thread(target=server.acl.add_user, args=("dj", id)) for id in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(members(server)[0]) == [0, 1, 2, 3, 4]
