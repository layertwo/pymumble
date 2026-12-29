# Stub for the protoc output: protoc builds these classes at import time.
from typing import Generic, Iterable, Iterator, TypeVar

_T = TypeVar("_T")

class FieldDescriptor:
    name: str
    number: int
    type: int

class RepeatedScalar(Generic[_T]):
    def append(self, value: _T) -> None: ...
    def extend(self, values: Iterable[_T]) -> None: ...
    def __iter__(self) -> Iterator[_T]: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> _T: ...

class RepeatedMessage(Generic[_T]):
    def add(self, **kwargs: object) -> _T: ...
    def append(self, value: _T) -> None: ...
    def extend(self, values: Iterable[_T]) -> None: ...
    def __iter__(self) -> Iterator[_T]: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> _T: ...

class Message:
    def __init__(self, **kwargs: object) -> None: ...
    def ByteSize(self) -> int: ...
    def SerializeToString(self) -> bytes: ...
    def ParseFromString(self, data: bytes) -> int: ...
    def HasField(self, field_name: str) -> bool: ...
    def ListFields(self) -> list[tuple[FieldDescriptor, object]]: ...
    def Clear(self) -> None: ...
    def CopyFrom(self, other: Message) -> None: ...

DESCRIPTOR: object

class ACL(Message):
    class ChanGroup(Message):
        name: str
        inherited: bool
        inherit: bool
        inheritable: bool
        add: RepeatedScalar[int]
        remove: RepeatedScalar[int]
        inherited_members: RepeatedScalar[int]

    class ChanACL(Message):
        apply_here: bool
        apply_subs: bool
        inherited: bool
        user_id: int
        group: str
        grant: int
        deny: int

    channel_id: int
    inherit_acls: bool
    groups: RepeatedMessage["ACL.ChanGroup"]
    acls: RepeatedMessage["ACL.ChanACL"]
    query: bool

class Authenticate(Message):
    username: str
    password: str
    tokens: RepeatedScalar[str]
    celt_versions: RepeatedScalar[int]
    opus: bool
    client_type: int

class BanList(Message):
    class BanEntry(Message):
        address: bytes
        mask: int
        name: str
        hash: str
        reason: str
        start: str
        duration: int

    bans: RepeatedMessage["BanList.BanEntry"]
    query: bool

class ChannelRemove(Message):
    channel_id: int

class ChannelState(Message):
    channel_id: int
    parent: int
    name: str
    links: RepeatedScalar[int]
    description: str
    links_add: RepeatedScalar[int]
    links_remove: RepeatedScalar[int]
    temporary: bool
    position: int
    description_hash: bytes
    max_users: int
    is_enter_restricted: bool
    can_enter: bool

class CodecVersion(Message):
    alpha: int
    beta: int
    prefer_alpha: bool
    opus: bool

class ContextAction(Message):
    session: int
    channel_id: int
    action: str

class ContextActionModify(Message):
    class Context:
        Server: int
        Channel: int
        User: int
        @staticmethod
        def Name(number: int) -> str: ...
        @staticmethod
        def Value(name: str) -> int: ...

    class Operation:
        Add: int
        Remove: int
        @staticmethod
        def Name(number: int) -> str: ...
        @staticmethod
        def Value(name: str) -> int: ...

    action: str
    text: str
    context: int
    operation: int

class CryptSetup(Message):
    key: bytes
    client_nonce: bytes
    server_nonce: bytes

class PermissionDenied(Message):
    class DenyType:
        Text: int
        Permission: int
        SuperUser: int
        ChannelName: int
        TextTooLong: int
        H9K: int
        TemporaryChannel: int
        MissingCertificate: int
        UserName: int
        ChannelFull: int
        NestingLimit: int
        ChannelCountLimit: int
        ChannelListenerLimit: int
        UserListenerLimit: int
        @staticmethod
        def Name(number: int) -> str: ...
        @staticmethod
        def Value(name: str) -> int: ...

    permission: int
    channel_id: int
    session: int
    reason: str
    type: int
    name: str

class PermissionQuery(Message):
    channel_id: int
    permissions: int
    flush: bool

class Ping(Message):
    timestamp: int
    good: int
    late: int
    lost: int
    resync: int
    udp_packets: int
    tcp_packets: int
    udp_ping_avg: float
    udp_ping_var: float
    tcp_ping_avg: float
    tcp_ping_var: float

class PluginDataTransmission(Message):
    senderSession: int
    receiverSessions: RepeatedScalar[int]
    data: bytes
    dataID: str

class QueryUsers(Message):
    ids: RepeatedScalar[int]
    names: RepeatedScalar[str]

class Reject(Message):
    class RejectType:
        WrongVersion: int
        InvalidUsername: int
        WrongUserPW: int
        WrongServerPW: int
        UsernameInUse: int
        ServerFull: int
        NoCertificate: int
        AuthenticatorFail: int
        NoNewConnections: int
        @staticmethod
        def Name(number: int) -> str: ...
        @staticmethod
        def Value(name: str) -> int: ...

    type: int
    reason: str

class RequestBlob(Message):
    session_texture: RepeatedScalar[int]
    session_comment: RepeatedScalar[int]
    channel_description: RepeatedScalar[int]

class ServerConfig(Message):
    max_bandwidth: int
    welcome_text: str
    allow_html: bool
    message_length: int
    image_message_length: int
    max_users: int
    recording_allowed: bool

class ServerSync(Message):
    session: int
    max_bandwidth: int
    welcome_text: str
    permissions: int

class SuggestConfig(Message):
    version_v1: int
    version_v2: int
    positional: bool
    push_to_talk: bool

class TextMessage(Message):
    actor: int
    session: RepeatedScalar[int]
    channel_id: RepeatedScalar[int]
    tree_id: RepeatedScalar[int]
    message: str

class UDPTunnel(Message):
    packet: bytes

class UserList(Message):
    class User(Message):
        user_id: int
        name: str
        last_seen: str
        last_channel: int

    users: RepeatedMessage["UserList.User"]

class UserRemove(Message):
    session: int
    actor: int
    reason: str
    ban: bool

class UserState(Message):
    class VolumeAdjustment(Message):
        listening_channel: int
        volume_adjustment: float

    session: int
    actor: int
    name: str
    user_id: int
    channel_id: int
    mute: bool
    deaf: bool
    suppress: bool
    self_mute: bool
    self_deaf: bool
    texture: bytes
    plugin_context: bytes
    plugin_identity: str
    comment: str
    hash: str
    comment_hash: bytes
    texture_hash: bytes
    priority_speaker: bool
    recording: bool
    temporary_access_tokens: RepeatedScalar[str]
    listening_channel_add: RepeatedScalar[int]
    listening_channel_remove: RepeatedScalar[int]
    listening_volume_adjustment: RepeatedMessage["UserState.VolumeAdjustment"]

class UserStats(Message):
    class Stats(Message):
        good: int
        late: int
        lost: int
        resync: int

    class RollingStats(Message):
        time_window: int
        from_client: "UserStats.Stats"
        from_server: "UserStats.Stats"

    session: int
    stats_only: bool
    certificates: RepeatedScalar[bytes]
    from_client: "UserStats.Stats"
    from_server: "UserStats.Stats"
    udp_packets: int
    tcp_packets: int
    udp_ping_avg: float
    udp_ping_var: float
    tcp_ping_avg: float
    tcp_ping_var: float
    version: "Version"
    celt_versions: RepeatedScalar[int]
    address: bytes
    bandwidth: int
    onlinesecs: int
    idlesecs: int
    strong_certificate: bool
    opus: bool
    rolling_stats: "UserStats.RollingStats"

class Version(Message):
    version_v1: int
    version_v2: int
    release: str
    os: str
    os_version: str

class VoiceTarget(Message):
    class Target(Message):
        session: RepeatedScalar[int]
        channel_id: int
        group: str
        links: bool
        children: bool

    id: int
    targets: RepeatedMessage["VoiceTarget.Target"]
