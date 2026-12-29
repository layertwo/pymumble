from threading import Lock
from typing import Any, Optional, Union

from pymumble_py3.constants import (
    PYMUMBLE_CMD_AUTHENTICATE,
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
    MessageType,
)


class Cmd:
    """
    Define a command object, used to ask an action from the pymumble thread,
    usually to forward to the murmur server
    """

    def __init__(self) -> None:
        self.cmd_id: Optional[int] = None
        self.lock = Lock()

        self.cmd: Optional[Union[str, int]] = None  # message type to send, set by the subclasses
        self.parameters: dict[str, Any] = {}  # heterogeneous, key depends on the command
        self.response: Optional[bool] = None


class MoveCmd(Cmd):
    """Command to move a user from channel"""

    def __init__(self, session: int, channel_id: int) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_MOVE
        self.parameters = {"session": session, "channel_id": channel_id}


class TextMessage(Cmd):
    """Command to send a text message"""

    def __init__(self, session: int, channel_id: int, message: str) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_TEXTMESSAGE
        self.parameters = {"session": session, "channel_id": channel_id, "message": message}


class TextPrivateMessage(Cmd):
    """Command to send a private text message"""

    def __init__(self, session: int, message: str) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_TEXTPRIVATEMESSAGE
        self.parameters = {"session": session, "message": message}


class ModUserState(Cmd):
    """Command to change a user state"""

    def __init__(self, session: int, params: dict[str, Any]) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_MODUSERSTATE
        self.parameters = params


class RemoveUser(Cmd):
    """Command to kick (ban=False) or ban (ban=True) a user"""

    def __init__(self, session: int, params: dict[str, Any]) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_REMOVEUSER
        self.parameters = params


class CreateChannel(Cmd):
    """Command to create channel"""

    def __init__(self, parent: int, name: str, temporary: bool) -> None:
        Cmd.__init__(self)

        self.cmd = MessageType.CHANNELSTATE
        self.parameters = {"parent": parent, "name": name, "temporary": temporary}


class RemoveChannel(Cmd):
    """Command to create channel"""

    def __init__(self, channel_id: int) -> None:
        Cmd.__init__(self)

        self.cmd = MessageType.CHANNELREMOVE
        self.parameters = {"channel_id": channel_id}


class UpdateChannel(Cmd):
    """Command to update channel"""

    def __init__(self, params: dict[str, Any]) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_UPDATECHANNEL
        self.parameters = params


class VoiceTarget(Cmd):
    """Command to create a whisper"""

    def __init__(self, voice_id: int, targets: list[int]) -> None:
        Cmd.__init__(self)

        self.cmd = MessageType.VOICETARGET
        self.parameters = {"id": voice_id, "targets": targets}


class LinkChannel(Cmd):
    """Command to link channel"""

    def __init__(self, params: dict[str, Any]) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_LINKCHANNEL
        self.parameters = params


class UnlinkChannel(Cmd):
    """Command to unlink channel"""

    def __init__(self, params: dict[str, Any]) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_UNLINKCHANNEL
        self.parameters = params


class Authenticate(Cmd):
    """Command to send an Authenticate message, used to pass a token when moving"""

    def __init__(self, username: str, password: str, tokens: list[str], opus: bool) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_AUTHENTICATE
        self.parameters = {
            "username": username,
            "password": password,
            "tokens": tokens,
            "opus": opus,
        }


class QueryACL(Cmd):
    """Command to query ACL information for channel"""

    def __init__(self, channel_id: int) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_QUERYACL
        self.parameters = {"channel_id": channel_id}


class UpdateACL(Cmd):
    """Command to Update ACL information for channel"""

    def __init__(
        self,
        channel_id: int,
        inherit_acls: bool,
        chan_group: list[dict[str, Any]],
        chan_acl: list[dict[str, Any]],
    ) -> None:
        Cmd.__init__(self)

        self.cmd = PYMUMBLE_CMD_UPDATEACL
        self.parameters = {
            "channel_id": channel_id,
            "inherit_acls": inherit_acls,
            "chan_group": chan_group,
            "chan_acl": chan_acl,
        }
