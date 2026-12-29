from threading import Lock
from typing import TYPE_CHECKING, Any, Optional

from pymumble_py3.constants import (
    PYMUMBLE_CLBK_USERCREATED,
    PYMUMBLE_CLBK_USERREMOVED,
    PYMUMBLE_CLBK_USERUPDATED,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError
from pymumble_py3.messages import (
    Authenticate,
    ModUserState,
    MoveCmd,
    RemoveUser,
    TextPrivateMessage,
)
from pymumble_py3.mumble_pb2 import UserRemove, UserState
from pymumble_py3.soundqueue import SoundQueue

if TYPE_CHECKING:
    from pymumble_py3.callbacks import CallBacks
    from pymumble_py3.mumble import Mumble


class Users(dict[int, "User"]):
    """Object that stores and update all connected users"""

    def __init__(self, mumble_object: "Mumble", callbacks: "CallBacks") -> None:
        self.mumble_object = mumble_object
        self.callbacks = callbacks

        self.myself: Optional[User] = None  # user object of the pymumble thread itself
        self.myself_session = 0  # session number of the pymumble thread itself, 0 until known
        self.lock = Lock()

    def update(self, message: UserState) -> None:  # type: ignore[override]  # takes a server message
        """Update a user information, based on the incoming message"""
        self.lock.acquire()

        if message.session not in self:
            self[message.session] = User(self.mumble_object, message)
            self.callbacks(PYMUMBLE_CLBK_USERCREATED, self[message.session])
            if message.session == self.myself_session:
                self.myself = self[message.session]
        else:
            actions = self[message.session].update(message)
            self.callbacks(PYMUMBLE_CLBK_USERUPDATED, self[message.session], actions)

        self.lock.release()

    def remove(self, message: UserRemove) -> None:
        """Remove a user object based on server info"""
        self.lock.acquire()

        if message.session in self:
            user = self[message.session]
            del self[message.session]
            self.callbacks(PYMUMBLE_CLBK_USERREMOVED, user, message)

        self.lock.release()

    def set_myself(self, session: int) -> None:
        """Set the "myself" user"""
        self.myself_session = session
        if session in self:
            self.myself = self[session]

    def count(self) -> int:
        """Return the count of connected users"""
        return len(self)


class User(dict[str, Any]):  # server fields, mixed types
    """Object that store one user"""

    def __init__(self, mumble_object: "Mumble", message: UserState) -> None:
        self.mumble_object = mumble_object
        self["session"] = message.session
        self["channel_id"] = 0
        self.update(message)

        self.sound: Optional[SoundQueue]
        if mumble_object.receive_sound:

            self.sound = SoundQueue(self.mumble_object)  # will hold this user incoming audio
        else:
            self.sound = None

    def update(self, message: UserState) -> dict[str, object]:  # type: ignore[override]  # takes a server message
        """Update user state, based on an incoming message"""
        actions: dict[str, object] = {}

        if message.HasField("actor"):
            actions["actor"] = message.actor

        for field, value in message.ListFields():
            if field.name in (
                "session",
                "actor",
                "comment",
                "texture",
                "plugin_context",
                "plugin_identity",
            ):
                continue
            actions.update(self.update_field(field.name, value))

        if message.HasField("comment_hash"):
            if message.HasField("comment"):
                self.mumble_object.blobs[message.comment_hash] = message.comment
            else:
                self.mumble_object.blobs.get_user_comment(message.comment_hash)
        if message.HasField("texture_hash"):
            if message.HasField("texture"):
                self.mumble_object.blobs[message.texture_hash] = message.texture
            else:
                self.mumble_object.blobs.get_user_texture(message.texture_hash)

        return actions  # return a dict, useful for the callback functions

    def update_field(self, name: str, field: object) -> dict[str, object]:
        """Update one state value for a user"""
        actions: dict[str, object] = {}
        if name not in self or self[name] != field:
            self[name] = field
            actions[name] = field

        return actions

    def get_property(self, property: str) -> object:
        if property in self:
            return self[property]
        else:
            return None

    def mute(self) -> None:
        """Mute a user"""
        params = {"session": self["session"]}

        if self["session"] == self.mumble_object.users.myself_session:
            params["self_mute"] = True
        else:
            params["mute"] = True

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def unmute(self) -> None:
        """Unmute a user"""
        params = {"session": self["session"]}

        if self["session"] == self.mumble_object.users.myself_session:
            params["self_mute"] = False
        else:
            params["mute"] = False

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def deafen(self) -> None:
        """Deafen a user"""
        params = {"session": self["session"]}

        if self["session"] == self.mumble_object.users.myself_session:
            params["self_deaf"] = True
        else:
            params["deaf"] = True

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def undeafen(self) -> None:
        """Undeafen a user"""
        params = {"session": self["session"]}

        if self["session"] == self.mumble_object.users.myself_session:
            params["self_deaf"] = False
        else:
            params["deaf"] = False

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def suppress(self) -> None:
        """Disable a user"""
        params = {"session": self["session"], "suppress": True}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def unsuppress(self) -> None:
        """Enable a user"""
        params = {"session": self["session"], "suppress": False}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def recording(self) -> None:
        """Set the user as recording"""
        params = {"session": self["session"], "recording": True}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def unrecording(self) -> None:
        """Set the user as not recording"""
        params = {"session": self["session"], "recording": False}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def comment(self, comment: str) -> None:
        """Set the user comment"""
        params = {"session": self["session"], "comment": comment}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def texture(self, texture: bytes) -> None:
        """Set the user texture"""
        params = {"session": self["session"], "texture": texture}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def register(self) -> None:
        """Register the user (mostly for myself)"""
        params = {"session": self["session"], "user_id": 0}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def update_context(self, context_name: str) -> None:
        params = {"session": self["session"], "plugin_context": context_name}
        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def move_in(self, channel_id: int, token: Optional[str] = None) -> None:
        if token:
            tokens = list(self.mumble_object.tokens) + [token]
            authenticate = Authenticate(
                self.mumble_object.user, self.mumble_object.password, tokens, True
            )
            self.mumble_object.execute_command(authenticate, blocking=False)

        session = self.mumble_object.users.myself_session
        cmd = MoveCmd(session, channel_id)
        self.mumble_object.execute_command(cmd)

    def send_text_message(self, message: str) -> None:
        """Send a text message to the user."""

        # TODO: This check should be done inside execute_command()
        # However, this is currently not possible because execute_command() does
        # not actually execute the command.
        if len(message) > self.mumble_object.get_max_image_length() != 0:
            raise ImageTooBigError(self.mumble_object.get_max_image_length())

        if not ("<img" in message and "src" in message):
            if len(message) > self.mumble_object.get_max_message_length() != 0:
                raise TextTooLongError(self.mumble_object.get_max_message_length())

        cmd = TextPrivateMessage(self["session"], message)
        self.mumble_object.execute_command(cmd)

    def kick(self, reason: str = "") -> None:
        params = {"session": self["session"], "reason": reason, "ban": False}

        cmd = RemoveUser(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def ban(self, reason: str = "") -> None:
        params = {"session": self["session"], "reason": reason, "ban": True}

        cmd = RemoveUser(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def add_listening_channels(self, channel: int) -> None:
        """Add user to listening channel"""
        params = {"session": self["session"], "listening_channel_add": channel}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)

    def remove_listening_channels(self, channel: int) -> None:
        """Remove user from listening channel"""
        params = {"session": self["session"], "listening_channel_remove": channel}

        cmd = ModUserState(self.mumble_object.users.myself_session, params)
        self.mumble_object.execute_command(cmd)
