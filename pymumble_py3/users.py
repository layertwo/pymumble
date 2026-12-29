import math
from threading import Lock
from typing import TYPE_CHECKING, Any, Optional

from pymumble_py3.constants import (
    PYMUMBLE_CLBK_USERCREATED,
    PYMUMBLE_CLBK_USERREMOVED,
    PYMUMBLE_CLBK_USERUPDATED,
    MessageType,
)
from pymumble_py3.errors import ImageTooBigError, TextTooLongError
from pymumble_py3.messages import Cmd
from pymumble_py3.mumble_pb2 import Authenticate, RequestBlob, TextMessage, UserRemove, UserState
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
        with self.lock:
            if message.session not in self:
                if not message.HasField("name"):  # late update of a removed user
                    return
                self[message.session] = User(self.mumble_object, message)
                self.callbacks(PYMUMBLE_CLBK_USERCREATED, self[message.session])
                if message.session == self.myself_session:
                    self.myself = self[message.session]
            else:
                actions = self[message.session].update(message)
                self.callbacks(PYMUMBLE_CLBK_USERUPDATED, self[message.session], actions)

    def remove(self, message: UserRemove) -> None:
        """Remove a user object based on server info"""
        with self.lock:
            if message.session in self:
                user = self[message.session]
                del self[message.session]
                self.callbacks(PYMUMBLE_CLBK_USERREMOVED, user, message)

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
                "plugin_context",
                "plugin_identity",
            ):
                continue
            actions.update(self.update_field(field.name, value))

        # long content is announced by its hash alone, and sent without it when requested
        if message.HasField("comment_hash") and not message.HasField("comment"):
            self.pop("comment", None)
            request = RequestBlob(session_comment=[self["session"]])
            self.mumble_object.send_message(MessageType.REQUESTBLOB, request)
        if message.HasField("texture_hash") and not message.HasField("texture"):
            self.pop("texture", None)  # up to 128 KB per user, so left to request_texture()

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

    def request_texture(self) -> None:
        """Ask the server for the image of a user, which then comes as a user update"""
        request = RequestBlob(session_texture=[self["session"]])
        self.mumble_object.execute_command(Cmd(MessageType.REQUESTBLOB, request))

    def _send_state(self, **fields: Any) -> None:
        """Ask the server to change these UserState fields"""
        message = UserState(session=self["session"], **fields)
        self.mumble_object.execute_command(Cmd(MessageType.USERSTATE, message))

    def _send_flag(self, name: str, value: bool) -> None:
        """Change mute or deaf, which are self_mute and self_deaf on our own user"""
        if self["session"] == self.mumble_object.users.myself_session:
            name = "self_" + name
        self._send_state(**{name: value})

    def mute(self) -> None:
        """Mute a user"""
        self._send_flag("mute", True)

    def unmute(self) -> None:
        """Unmute a user"""
        self._send_flag("mute", False)

    def deafen(self) -> None:
        """Deafen a user"""
        self._send_flag("deaf", True)

    def undeafen(self) -> None:
        """Undeafen a user"""
        self._send_flag("deaf", False)

    def suppress(self) -> None:
        """Disable a user"""
        self._send_state(suppress=True)

    def unsuppress(self) -> None:
        """Enable a user"""
        self._send_state(suppress=False)

    def recording(self) -> None:
        """Set the user as recording"""
        self._send_state(recording=True)

    def unrecording(self) -> None:
        """Set the user as not recording"""
        self._send_state(recording=False)

    def comment(self, comment: str) -> None:
        """Set the user comment"""
        self._send_state(comment=comment)

    def texture(self, texture: bytes) -> None:
        """Set the user texture"""
        self._send_state(texture=texture)

    def register(self) -> None:
        """Register the user (mostly for myself)"""
        self._send_state(user_id=0)

    def update_context(self, context_name: bytes) -> None:
        self._send_state(plugin_context=context_name)

    def move_in(self, channel_id: int, token: Optional[str] = None) -> None:
        """Ask to move the user to a channel. The token is added to the access tokens of the bot"""
        if token:
            authenticate = Authenticate(
                username=self.mumble_object.user,
                password=self.mumble_object.password,
                tokens=list(self.mumble_object.tokens) + [token],
                opus=True,
            )
            self.mumble_object.execute_command(
                Cmd(MessageType.AUTHENTICATE, authenticate), blocking=False
            )

        self._send_state(channel_id=channel_id)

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

        text_message = TextMessage(session=[self["session"]], message=message)
        self.mumble_object.execute_command(Cmd(MessageType.TEXTMESSAGE, text_message))

    def _send_remove(self, reason: str, ban: bool) -> None:
        message = UserRemove(session=self["session"], reason=reason, ban=ban)
        self.mumble_object.execute_command(Cmd(MessageType.USERREMOVE, message))

    def kick(self, reason: str = "") -> None:
        self._send_remove(reason, ban=False)

    def ban(self, reason: str = "") -> None:
        self._send_remove(reason, ban=True)

    def add_listening_channels(self, channel: list[int]) -> None:
        """Add user to listening channels"""
        self._send_state(listening_channel_add=channel)

    def remove_listening_channels(self, channel: list[int]) -> None:
        """Remove user from listening channels"""
        self._send_state(listening_channel_remove=channel)

    def set_listening_volume(self, channel_id: int, volume: float) -> None:
        """Set the volume of a channel the bot listens to, 1 is unchanged"""
        adjustment = UserState.VolumeAdjustment(
            listening_channel=channel_id, volume_adjustment=volume
        )
        # the packets cannot tell 0 from a volume that is not set
        if not 0 < adjustment.volume_adjustment < math.inf:
            raise ValueError("the volume must be a number above 0")
        self._send_state(listening_volume_adjustment=[adjustment])
