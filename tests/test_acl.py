from typing import TYPE_CHECKING, Any, Callable, Optional, cast

import pytest

from conftest import FakeMumble
from pymumble_py3 import acl as acl_module
from pymumble_py3.acl import ACL, ChanACL, ChanGroup
from pymumble_py3.constants import MessageType
from pymumble_py3.errors import ACLChanGroupNotExist
from pymumble_py3.mumble_pb2 import ACL as ACLMessage

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


class FakeChannel:
    def __init__(self, acl: ACL) -> None:
        self.acl = acl
        self.requests = 0
        self.on_request: Optional[Callable[[], None]] = None

    def request_acl(self) -> None:
        self.requests += 1
        if self.on_request:
            self.on_request()


def make_acl() -> tuple[ACL, FakeMumble, FakeChannel]:
    mumble = FakeMumble()
    acl = ACL(cast("Mumble", mumble), channel_id=7)
    channel = FakeChannel(acl)
    cast(Any, mumble).channels = {7: channel}
    return acl, mumble, channel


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


def test_update_signals_waiters() -> None:
    acl, _, _ = make_acl()
    message = ACLMessage()
    message.channel_id = 7
    message.groups.add(name="admin")

    acl.update(message)

    assert acl.groups_updated.is_set()


def test_update_existing_groups_and_acls() -> None:
    acl, _, _ = make_acl()
    acl.groups["admin"] = ChanGroup()
    acl.acls[("admin", 0)] = ChanACL()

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


def test_request_group_update_existing() -> None:
    acl, mumble, channel = make_acl()
    acl.groups["admin"] = ChanGroup()
    acl.request_group_update("admin")
    assert channel.requests == 0


def test_request_group_update_waits() -> None:
    acl, _, channel = make_acl()

    def answer() -> None:
        message = ACLMessage()
        message.channel_id = 7
        message.groups.add(name="admin")
        acl.update(message)

    channel.on_request = answer
    acl.request_group_update("admin")
    assert channel.requests == 1


def test_request_group_update_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    acl, _, channel = make_acl()
    monkeypatch.setattr(acl_module, "ACL_TIMEOUT", 0.01)
    with pytest.raises(ACLChanGroupNotExist):
        acl.request_group_update("admin")
    assert channel.requests == 1


def group_acl() -> tuple[ACL, FakeMumble, ChanGroup]:
    acl, mumble, _ = make_acl()
    group = ChanGroup()
    group.name = "admin"
    acl.groups["admin"] = group
    acl.acls[("admin", 0)] = ChanACL()
    return acl, mumble, group


def sent_group(mumble: FakeMumble) -> Any:
    message_type, message = mumble.last_command()
    assert message_type == MessageType.ACL
    (group,) = message.groups
    return group


def test_add_user() -> None:
    acl, mumble, group = group_acl()
    acl.add_user("admin", 1)
    acl.add_user("admin", 1)
    assert group.add == [1]
    assert sent_group(mumble) == ACLMessage.ChanGroup(name="admin", add=[1])


def test_del_user() -> None:
    acl, mumble, group = group_acl()
    group.add = [1]
    acl.del_user("admin", 1)
    assert group.add == []
    assert sent_group(mumble) == ACLMessage.ChanGroup(name="admin")


def test_add_remove_user() -> None:
    acl, mumble, group = group_acl()
    acl.add_remove_user("admin", 1)
    acl.add_remove_user("admin", 1)
    assert group.remove == [1]
    assert sent_group(mumble) == ACLMessage.ChanGroup(name="admin", remove=[1])


def test_del_remove_user() -> None:
    acl, mumble, group = group_acl()
    group.remove = [1]
    acl.del_remove_user("admin", 1)
    assert group.remove == []
    assert sent_group(mumble) == ACLMessage.ChanGroup(name="admin")


def test_send_update() -> None:
    acl, mumble, group = group_acl()
    group.inherited, group.inherit, group.inheritable = False, True, False
    group.add, group.remove, group.inherited_members = [1], [2], [3]
    own = ChanACL()
    own.group, own.inherited, own.apply_here, own.grant = "admin", False, True, 0
    from_parent = ChanACL()
    from_parent.group, from_parent.inherited = "all", True
    # group_acl() adds an entry with inherited unset, which protobuf reads as True
    acl.acls.update({("admin", 1): own, ("all", 0): from_parent})

    acl.send_update()

    assert mumble.last_command() == (
        MessageType.ACL,
        ACLMessage(
            channel_id=7,
            inherit_acls=False,
            groups=[
                {
                    "name": "admin",
                    "inherited": False,
                    "inherit": True,
                    "inheritable": False,
                    "add": [1],
                    "remove": [2],
                }
            ],
            acls=[{"group": "admin", "inherited": False, "apply_here": True, "grant": 0}],
            query=False,
        ),
    )
