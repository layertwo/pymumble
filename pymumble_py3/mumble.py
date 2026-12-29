# -*- coding: utf-8 -*-
import contextlib
import logging
import select
import socket
import ssl
import struct
import threading
import time
import warnings
from collections import deque
from typing import Any, Optional, TypedDict, cast

from google.protobuf.message import DecodeError, Message

from pymumble_py3.callbacks import CallBacks
from pymumble_py3.channels import Channel, Channels
from pymumble_py3.constants import (
    PYMUMBLE_AUDIO_PER_PACKET,
    PYMUMBLE_AUDIO_TYPE_OPUS,
    PYMUMBLE_AUDIO_TYPE_OPUS_PROFILE,
    PYMUMBLE_AUDIO_TYPE_PING,
    PYMUMBLE_BANDWIDTH,
    PYMUMBLE_CLBK_ACLRECEIVED,
    PYMUMBLE_CLBK_CONNECTED,
    PYMUMBLE_CLBK_CONTEXTACTIONRECEIVED,
    PYMUMBLE_CLBK_DISCONNECTED,
    PYMUMBLE_CLBK_PERMISSIONDENIED,
    PYMUMBLE_CLBK_SOUNDRECEIVED,
    PYMUMBLE_CLBK_TEXTMESSAGERECEIVED,
    PYMUMBLE_COMMAND_TIMEOUT,
    PYMUMBLE_CONNECTION_RETRY_INTERVAL,
    PYMUMBLE_LOOP_RATE,
    PYMUMBLE_OS_STRING,
    PYMUMBLE_OS_VERSION_STRING,
    PYMUMBLE_PING_DELAY,
    PYMUMBLE_PROTOBUF_AUDIO,
    PYMUMBLE_PROTOCOL_VERSION,
    PYMUMBLE_READ_BUFFER_SIZE,
    PYMUMBLE_VERSION_STRING,
    ConnectionState,
    MessageType,
)
from pymumble_py3.errors import CodecNotSupportedError, ConnectionRejectedError
from pymumble_py3.messages import Cmd
from pymumble_py3.mumble_pb2 import (
    ACL,
    Authenticate,
    BanList,
    ChannelRemove,
    ChannelState,
    CodecVersion,
    ContextAction,
    ContextActionModify,
    CryptSetup,
    PermissionDenied,
    PermissionQuery,
    Ping,
    QueryUsers,
    Reject,
    RequestBlob,
    ServerConfig,
    ServerSync,
    TextMessage,
    UserList,
    UserRemove,
    UserState,
    UserStats,
    Version,
    VoiceTarget,
)
from pymumble_py3.mumble_udp_pb2 import Audio
from pymumble_py3.soundoutput import SoundOutput
from pymumble_py3.soundqueue import SoundChunk
from pymumble_py3.tools import InvalidVarInt, VarInt, send_all
from pymumble_py3.udp import UdpAudio
from pymumble_py3.users import User, Users

# trying again gives the same answer, and gets the address banned after a few attempts
PERMANENT_REJECTS = (
    Reject.WrongVersion,
    Reject.InvalidUsername,
    Reject.WrongUserPW,
    Reject.WrongServerPW,
    Reject.NoCertificate,
)


class PingStats(TypedDict):
    last_rcv: int
    time_send: int
    nb: int
    avg: float
    var: float


def _wrap_socket(
    sock: socket.socket,
    keyfile: Optional[str] = None,
    certfile: Optional[str] = None,
    verify_mode: ssl.VerifyMode = ssl.CERT_NONE,
    server_hostname: Optional[str] = None,
) -> ssl.SSLSocket:
    ssl_context = ssl.create_default_context()
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    if certfile:
        ssl_context.load_cert_chain(certfile, keyfile)
    ssl_context.check_hostname = (verify_mode != ssl.CERT_NONE) and (server_hostname is not None)
    ssl_context.verify_mode = verify_mode
    return ssl_context.wrap_socket(sock, server_hostname=server_hostname)


class Mumble(threading.Thread):
    """
    Mumble client library main object.
    basically a thread
    """

    def __init__(
        self,
        host: str,
        user: str,
        port: int = 64738,
        password: str = "",
        certfile: Optional[str] = None,
        keyfile: Optional[str] = None,
        reconnect: bool = False,
        tokens: Optional[list[str]] = None,
        stereo: bool = False,
        debug: bool = False,
        client_type: int = 0,
        verify_mode: ssl.VerifyMode = ssl.CERT_NONE,
        server_hostname: Optional[str] = None,
        udp: bool = True,
    ) -> None:
        """
        host=mumble server hostname or address
        port=mumble server port
        user=user to use for the connection
        password=password for the connection
        certfile=client certificate to authenticate the connection
        keyfile=private key associated with the client certificate
        reconnect=if True, try to reconnect if disconnected
        tokens=channel access tokens as a list of strings
        stereo=enable stereo transmission
        debug=if True, send debugging messages (lot of...) to the stdout
        client_type=if 1, flag connection as bot
        verify_mode=TLS verification mode, use ssl.CERT_REQUIRED to check the server certificate
        server_hostname=hostname to verify, defaults to host
        udp=use UDP for audio when it works, otherwise TCP only
        """
        threading.Thread.__init__(self)

        if tokens is None:
            tokens = []
        self.Log = logging.getLogger("PyMumble")  # logging object for errors and debugging
        if debug:
            self.Log.setLevel(logging.DEBUG)
        else:
            self.Log.setLevel(logging.ERROR)

        if not self.Log.handlers:
            ch = logging.StreamHandler()
            ch.setLevel(logging.DEBUG)
            formatter = logging.Formatter("%(asctime)s-%(name)s-%(levelname)s-%(message)s")
            ch.setFormatter(formatter)
            self.Log.addHandler(ch)

        self.parent_thread: threading.Thread = (
            threading.current_thread()
        )  # main thread of the calling application
        self.mumble_thread: Optional[threading.Thread] = None  # thread of the mumble client library
        self.control_socket: Any = None  # None until connected; the code assumes a live socket

        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.verify_mode = verify_mode
        self.server_hostname = server_hostname or host
        if verify_mode == ssl.CERT_NONE:
            warnings.warn(
                "TLS certificate verification is disabled; pass verify_mode=ssl.CERT_REQUIRED to check the server",
                stacklevel=2,
            )
        self.certfile = certfile
        self.keyfile = keyfile
        self.reconnect: Optional[bool] = reconnect
        self.tokens: list[str] = tokens
        self.__opus_profile = PYMUMBLE_AUDIO_TYPE_OPUS_PROFILE
        self.stereo = stereo
        self.client_type = client_type
        self.use_udp = udp

        if stereo:
            self.Log.debug("Working in STEREO mode.")
        else:
            self.Log.debug("Working in MONO mode.")

        self.receive_sound = (
            False  # set to True to treat incoming audio, otherwise it is simply ignored
        )

        self.loop_rate = PYMUMBLE_LOOP_RATE

        self.application = PYMUMBLE_VERSION_STRING

        self.callbacks = CallBacks()  # callbacks management

        self.ready = threading.Event()  # set once the connection is established or has failed
        self.stopping = threading.Event()  # set by stop()

        self.positional: Optional[tuple[float, float, float]] = None

        self.requested_bandwidth: Optional[int] = None  # kept when connecting again
        self.server_max_bandwidth: Optional[int] = None
        self.sound_output: Optional[SoundOutput] = None

        self.init_connection()  # the state exists even if stop() is called before start()

    def init_connection(self) -> None:
        """Initialize variables that are local to a connection, (needed if the client automatically reconnect)"""
        self.ready.clear()  # wait again in case of reconnection

        self.connected = ConnectionState.NOT_CONNECTED
        self.control_socket = None

        self.bandwidth = self.requested_bandwidth or PYMUMBLE_BANDWIDTH
        self.server_max_bandwidth = None
        self.udp = UdpAudio(self) if self.use_udp and self.receive_sound else None
        self.udp_active = False  # True while audio goes over UDP
        self.protobuf_audio = False  # True if the server uses the packet format of Mumble 1.5

        # defaults according to https://wiki.mumble.info/wiki/Murmur.ini
        self.server_allow_html = True
        self.server_max_message_length = 5000
        self.server_max_image_message_length = 131072

        self.users = Users(
            self, self.callbacks
        )  # contains the server's connected users information
        self.channels = Channels(self, self.callbacks)  # contains the server's channels information
        if self.receive_sound:

            self.sound_output = SoundOutput(
                self,
                PYMUMBLE_AUDIO_PER_PACKET,
                self.bandwidth,
                stereo=self.stereo,
                opus_profile=self.__opus_profile,
            )  # manage the outgoing sounds
        else:
            self.sound_output = None
        self.commands: deque[Cmd] = deque()  # commands from the main to the mumble thread

        self.receive_buffer: bytes = bytes()  # initialize the control connection input buffer
        self.ping_stats: PingStats = {
            "last_rcv": 0,
            "time_send": 0,
            "nb": 0,
            "avg": 40.0,
            "var": 0.0,
        }  # Set / reset ping stats

    def run(self) -> None:
        """Connect to the server and start the loop in its thread.  Retry if requested"""
        self.mumble_thread = threading.current_thread()

        try:
            # loop if auto-reconnect is requested
            while not self.stopping.is_set() and self.parent_thread.is_alive():
                self.init_connection()  # reset the connection-specific object members

                if self.connect() >= ConnectionState.FAILED:  # some error occurred, exit here
                    self.ready.set()
                    if self.stopping.is_set():
                        break
                    if not self.reconnect or not self.parent_thread.is_alive():
                        raise ConnectionRejectedError(
                            "Connection error with the Mumble (murmur) Server"
                        )
                    else:
                        self.stopping.wait(PYMUMBLE_CONNECTION_RETRY_INTERVAL)
                        continue

                try:
                    with contextlib.suppress(socket.error):  # the connection is lost
                        self.loop()
                    self.connected = ConnectionState.NOT_CONNECTED
                except ConnectionRejectedError:
                    if not self.reconnect or not self.parent_thread.is_alive():
                        raise
                finally:
                    self.control_socket.close()
                    if self.udp:
                        self.udp.close()

                self.callbacks(PYMUMBLE_CLBK_DISCONNECTED)
                if not self.reconnect or not self.parent_thread.is_alive():
                    break
                self.stopping.wait(PYMUMBLE_CONNECTION_RETRY_INTERVAL)
        finally:
            self.ready.set()  # nothing will come anymore, release the threads that wait

    def connect(self) -> ConnectionState:
        """Connect to the server"""
        try:
            # Get IPv4/IPv6 server address
            server_info = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        except socket.error:
            self.connected = ConnectionState.FAILED
            return self.connected

        # Try every address in turn, the first one may be unreachable
        self.Log.debug("connecting to %s on port %i.", self.host, self.port)
        for family, socktype, proto, canonname, sockaddr in server_info:
            if self.stopping.is_set():
                continue
            std_sock = socket.socket(family, socktype, proto)
            control_socket: Optional[ssl.SSLSocket] = None
            try:
                std_sock.settimeout(10)
                control_socket = _wrap_socket(
                    std_sock, self.keyfile, self.certfile, self.verify_mode, self.server_hostname
                )
                control_socket.connect(sockaddr)
                control_socket.setblocking(False)
            except OSError:
                (control_socket or std_sock).close()
                continue
            self.control_socket = control_socket
            break
        else:
            self.connected = ConnectionState.FAILED
            return self.connected

        try:
            # Perform the Mumble authentication
            version = Version()
            if PYMUMBLE_PROTOCOL_VERSION[2] > 255:
                version.version_v1 = (
                    (PYMUMBLE_PROTOCOL_VERSION[0] << 16) + (PYMUMBLE_PROTOCOL_VERSION[1] << 8) + 255
                )
            else:
                version.version_v1 = (
                    (PYMUMBLE_PROTOCOL_VERSION[0] << 16)
                    + (PYMUMBLE_PROTOCOL_VERSION[1] << 8)
                    + (PYMUMBLE_PROTOCOL_VERSION[2])
                )
            version.version_v2 = (
                (PYMUMBLE_PROTOCOL_VERSION[0] << 48)
                + (PYMUMBLE_PROTOCOL_VERSION[1] << 32)
                + (PYMUMBLE_PROTOCOL_VERSION[2] << 16)
            )
            version.release = self.application
            version.os = PYMUMBLE_OS_STRING
            version.os_version = PYMUMBLE_OS_VERSION_STRING
            self.Log.debug("sending: version: %s", version)
            self.send_message(MessageType.VERSION, version)

            authenticate = Authenticate()
            authenticate.username = self.user
            authenticate.password = self.password
            authenticate.tokens.extend(self.tokens)
            authenticate.opus = True
            authenticate.client_type = self.client_type
            self.Log.debug("sending: authenticate: %s", authenticate)
            self.send_message(MessageType.AUTHENTICATE, authenticate)
        except socket.error:
            self.control_socket.close()
            self.connected = ConnectionState.FAILED
            return self.connected

        self.connected = ConnectionState.AUTHENTICATING
        return self.connected

    def loop(self) -> None:
        """
        Main loop
        waiting for a message from the server for maximum self.loop_rate time
        take care of sending the ping
        take care of sending the queued commands to the server
        check on every iteration for outgoing sound
        check for disconnection
        """
        self.Log.debug("entering loop")

        last_ping = time.time()  # keep track of the last ping time

        # loop as long as the connection and the parent thread are alive
        while (
            self.connected not in (ConnectionState.NOT_CONNECTED, ConnectionState.FAILED)
            and self.parent_thread.is_alive()
            and not self.stopping.is_set()
        ):
            if last_ping + PYMUMBLE_PING_DELAY <= time.time():  # when it is time, send the ping
                self.ping()
                last_ping = time.time()
            if self.udp:
                self.udp.ping()

            if self.connected == ConnectionState.CONNECTED:
                # send the commands coming from the application to the server
                while True:
                    try:
                        command = self.commands.popleft()
                    except IndexError:  # empty; a timed-out caller may also remove the last one
                        break
                    self.treat_command(command)

                if self.sound_output:
                    self.sound_output.send_audio()  # send outgoing audio if available

            sockets = [self.control_socket]
            if self.udp and self.udp.socket:
                sockets.append(self.udp.socket)
            rlist, wlist, xlist = select.select(
                sockets, [], [self.control_socket], self.loop_rate
            )  # wait for a socket activity

            if self.udp and self.udp.socket in rlist:
                self.udp.receive()
            if self.control_socket in rlist:  # something to be read on the control socket
                self.read_control_messages()
            elif self.control_socket in xlist:  # socket was closed
                self.control_socket.close()
                self.connected = ConnectionState.NOT_CONNECTED

    def ping(self) -> None:
        """Send the keepalive through available channels"""
        ping = Ping()
        ping.timestamp = int(time.time())
        ping.tcp_ping_avg = self.ping_stats["avg"]
        ping.tcp_ping_var = self.ping_stats["var"]
        ping.tcp_packets = self.ping_stats["nb"]
        if self.udp:
            ping.good = self.udp.crypt.uiGood
            ping.late = self.udp.crypt.uiLate
            ping.lost = max(0, self.udp.crypt.uiLost)  # late packets are subtracted
            ping.resync = self.udp.resyncs
            ping.udp_packets = self.udp.pings
            ping.udp_ping_avg = self.udp.ping_average

        self.Log.debug("sending: ping: %s", ping)
        self.send_message(MessageType.PING, ping)
        self.ping_stats["time_send"] = int(time.time() * 1000)
        self.Log.debug(self.ping_stats["last_rcv"])
        if self.ping_stats["last_rcv"] != 0 and int(time.time() * 1000) > self.ping_stats[
            "last_rcv"
        ] + (60 * 1000):
            self.Log.debug("Ping too long ! Disconnected ?")
            self.connected = ConnectionState.NOT_CONNECTED

    def ping_response(self, mess: Ping) -> None:
        self.ping_stats["last_rcv"] = int(time.time() * 1000)
        ping = int(time.time() * 1000) - self.ping_stats["time_send"]
        old_avg = self.ping_stats["avg"]
        nb = self.ping_stats["nb"]
        new_avg = ((self.ping_stats["avg"] * nb) + ping) / (nb + 1)

        try:
            self.ping_stats["var"] = (
                self.ping_stats["var"]
                + pow(old_avg - new_avg, 2)
                + (1 / nb) * pow(ping - new_avg, 2)
            )
        except ZeroDivisionError:
            pass

        self.ping_stats["avg"] = new_avg
        self.ping_stats["nb"] += 1

    def send_message(self, type: int, message: Message) -> None:
        """Send a control message to the server"""
        packet = struct.pack("!HL", type, message.ByteSize()) + message.SerializeToString()
        send_all(self.control_socket, packet)

    def send_audio_packet(self, packet: bytes) -> None:
        """Send an audio packet to the server, over UDP if possible"""
        if not (self.udp and self.udp_active and self.udp.send(packet)):
            self.send_tunnel(packet)

    def send_tunnel(self, packet: bytes) -> None:
        """Send an audio packet to the server over the control connection"""
        send_all(
            self.control_socket, struct.pack("!HL", MessageType.UDPTUNNEL, len(packet)) + packet
        )

    def read_control_messages(self) -> None:
        """Read control messages coming from the server"""
        try:
            buffer = self.control_socket.recv(PYMUMBLE_READ_BUFFER_SIZE)
            # select() does not see the rest of a TLS record that is already decrypted
            if pending := self.control_socket.pending():
                buffer += self.control_socket.recv(pending)
        except socket.error:
            pass
        else:
            if not buffer:  # empty read means the peer closed, stop spinning on a readable socket
                self.connected = ConnectionState.NOT_CONNECTED
                return
            self.receive_buffer += buffer

        while len(self.receive_buffer) >= 6:  # header is present (type + length)
            self.Log.debug("read control connection")
            header = self.receive_buffer[0:6]

            type, size = struct.unpack("!HL", header)  # decode header

            if len(self.receive_buffer) < size + 6:  # if not length data, read further
                break

            message = self.receive_buffer[6 : size + 6]  # get the control message
            self.receive_buffer = self.receive_buffer[
                size + 6 :
            ]  # remove from the buffer the read part

            self.dispatch_control_message(type, message)

    def dispatch_control_message(self, type: int, message: bytes) -> None:
        """Dispatch control messages based on their type"""
        self.Log.debug("dispatch control message")
        mess: Message
        if type == MessageType.UDPTUNNEL:  # audio encapsulated in control message
            if self.sound_output:
                self.sound_received(message)

        elif type == MessageType.VERSION:
            mess = Version()
            mess.ParseFromString(message)
            self.Log.debug("message: Version : %s", mess)
            # servers before 1.5 only send version_v1
            self.protobuf_audio = mess.version_v2 >> 32 >= 0x10005 or mess.version_v1 >> 8 >= 0x105

        elif type == MessageType.AUTHENTICATE:
            mess = Authenticate()
            mess.ParseFromString(message)
            self.Log.debug("message: Authenticate : %s", mess)

        elif type == MessageType.PING:
            mess = Ping()
            mess.ParseFromString(message)
            self.Log.debug("message: Ping : %s", mess)
            self.ping_response(mess)

        elif type == MessageType.REJECT:
            mess = Reject()
            mess.ParseFromString(message)
            self.Log.debug("message: reject : %s", mess)
            self.connected = ConnectionState.FAILED
            self.ready.set()
            if mess.type in PERMANENT_REJECTS:
                self.reconnect = None
            raise ConnectionRejectedError(mess.reason)

        elif type == MessageType.SERVERSYNC:  # this message finish the connection process
            mess = ServerSync()
            mess.ParseFromString(message)
            self.Log.debug("message: serversync : %s", mess)
            self.users.set_myself(mess.session)
            self.server_max_bandwidth = mess.max_bandwidth
            self._apply_bandwidth(self.requested_bandwidth or mess.max_bandwidth)

            if self.connected == ConnectionState.AUTHENTICATING:
                self.connected = ConnectionState.CONNECTED
                self.ready.set()
                self.callbacks(PYMUMBLE_CLBK_CONNECTED)

        elif type == MessageType.CHANNELREMOVE:
            mess = ChannelRemove()
            mess.ParseFromString(message)
            self.Log.debug("message: ChannelRemove : %s", mess)

            self.channels.remove(mess.channel_id)

        elif type == MessageType.CHANNELSTATE:
            mess = ChannelState()
            mess.ParseFromString(message)
            self.Log.debug("message: channelstate : %s", mess)

            self.channels.update(mess)

        elif type == MessageType.USERREMOVE:
            mess = UserRemove()
            mess.ParseFromString(message)
            self.Log.debug("message: UserRemove : %s", mess)

            self.users.remove(mess)

        elif type == MessageType.USERSTATE:
            mess = UserState()
            mess.ParseFromString(message)
            self.Log.debug("message: userstate : %s", mess)

            self.users.update(mess)

        elif type == MessageType.BANLIST:
            mess = BanList()
            mess.ParseFromString(message)
            self.Log.debug("message: BanList : %s", mess)

        elif type == MessageType.TEXTMESSAGE:
            mess = TextMessage()
            mess.ParseFromString(message)
            self.Log.debug("message: TextMessage : %s", mess)

            self.callbacks(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, mess)

        elif type == MessageType.PERMISSIONDENIED:
            mess = PermissionDenied()
            mess.ParseFromString(message)
            self.Log.debug("message: PermissionDenied : %s", mess)

            self.callbacks(PYMUMBLE_CLBK_PERMISSIONDENIED, mess)

        elif type == MessageType.ACL:
            mess = ACL()
            mess.ParseFromString(message)
            self.Log.debug("message: ACL : %s", mess)
            channel = self.channels.get(mess.channel_id)
            if channel is None:  # the channel was removed before its ACL arrived
                self.Log.debug("message: ACL for unknown channel %s ignored", mess.channel_id)
                return
            channel.update_acl(mess)
            self.callbacks(PYMUMBLE_CLBK_ACLRECEIVED, mess)

        elif type == MessageType.QUERYUSERS:
            mess = QueryUsers()
            mess.ParseFromString(message)
            self.Log.debug("message: QueryUsers : %s", mess)

        elif type == MessageType.CRYPTSETUP:
            mess = CryptSetup()
            mess.ParseFromString(message)
            self.Log.debug("message: CryptSetup")  # the key does not belong in a log
            if self.udp:
                self.udp.setup(mess)
            self.ping()

        elif type == MessageType.CONTEXTACTIONMODIFY:
            mess = ContextActionModify()
            mess.ParseFromString(message)
            self.Log.debug("message: ContextActionModify : %s", mess)

            self.callbacks(PYMUMBLE_CLBK_CONTEXTACTIONRECEIVED, mess)

        elif type == MessageType.CONTEXTACTION:
            mess = ContextAction()
            mess.ParseFromString(message)
            self.Log.debug("message: ContextAction : %s", mess)

        elif type == MessageType.USERLIST:
            mess = UserList()
            mess.ParseFromString(message)
            self.Log.debug("message: UserList : %s", mess)

        elif type == MessageType.VOICETARGET:
            mess = VoiceTarget()
            mess.ParseFromString(message)
            self.Log.debug("message: VoiceTarget : %s", mess)

        elif type == MessageType.PERMISSIONQUERY:
            mess = PermissionQuery()
            mess.ParseFromString(message)
            self.Log.debug("message: PermissionQuery : %s", mess)

        elif type == MessageType.CODECVERSION:
            mess = CodecVersion()
            mess.ParseFromString(message)
            self.Log.debug("message: CodecVersion : %s", mess)
            if self.sound_output:
                self.sound_output.set_default_codec(mess)

        elif type == MessageType.USERSTATS:
            mess = UserStats()
            mess.ParseFromString(message)
            self.Log.debug("message: UserStats : %s", mess)

        elif type == MessageType.REQUESTBLOB:
            mess = RequestBlob()
            mess.ParseFromString(message)
            self.Log.debug("message: RequestBlob : %s", mess)

        elif type == MessageType.SERVERCONFIG:
            mess = ServerConfig()
            mess.ParseFromString(message)
            self.Log.debug("message: ServerConfig : %s", mess)
            for line in str(mess).split("\n"):
                items = line.split(":")
                if len(items) != 2:  # pragma: nocover
                    continue
                if items[0] == "allow_html":
                    self.server_allow_html = items[1].strip() == "true"
                elif items[0] == "message_length":
                    self.server_max_message_length = int(items[1].strip())
                elif items[0] == "image_message_length":
                    self.server_max_image_message_length = int(items[1].strip())

    def set_bandwidth(self, bandwidth: int) -> None:
        """Set the total allowed outgoing bandwidth"""
        self.requested_bandwidth = bandwidth
        self._apply_bandwidth(bandwidth)

    def _apply_bandwidth(self, bandwidth: int) -> None:
        """Use this outgoing bandwidth, within the limit of the server"""
        if self.server_max_bandwidth is not None and bandwidth > self.server_max_bandwidth:
            self.bandwidth = self.server_max_bandwidth
        else:
            self.bandwidth = bandwidth

        if self.sound_output:
            self.sound_output.set_bandwidth(
                self.bandwidth
            )  # communicate the update to the outgoing audio manager

    def sound_received(self, message: bytes) -> None:
        """Manage a received sound message, a malformed one is ignored"""
        try:
            if self.protobuf_audio:
                self._read_protobuf_sound(message)
            else:
                self._read_sound(message)
        except (IndexError, struct.error, InvalidVarInt, DecodeError) as error:
            self.Log.debug("malformed audio packet: %r", error)

    def _read_protobuf_sound(self, message: bytes) -> None:
        if message[0] != PYMUMBLE_PROTOBUF_AUDIO:
            return
        audio = Audio.FromString(message[1:])
        if audio.opus_data:
            self._add_sound(
                audio.sender_session,
                audio.opus_data,
                audio.frame_number,
                PYMUMBLE_AUDIO_TYPE_OPUS,
                audio.context,
                audio.volume_adjustment,
            )

    def _add_sound(
        self, session: int, data: bytes, sequence: int, type: int, target: int, volume: float = 1
    ) -> Optional[SoundChunk]:
        """Decode the audio of a user, return None if it is not used"""
        try:
            user = self.users[session]
            if user.sound is None:  # incoming audio is disabled
                return None  # pragma: nocover
            newsound = user.sound.add(data, sequence, type, target, volume)
        except CodecNotSupportedError as msg:
            print(msg)
            return None
        except KeyError:  # sound received after user removed
            return None
        if newsound is not None:  # None if audio is disabled for this user
            self.callbacks(PYMUMBLE_CLBK_SOUNDRECEIVED, user, newsound)
        return newsound

    def _read_sound(self, message: bytes) -> None:
        pos = 0

        (header,) = struct.unpack("!B", bytes([message[pos]]))  # extract the header
        type = (header & 0b11100000) >> 5
        target = header & 0b00011111
        pos += 1

        if type == PYMUMBLE_AUDIO_TYPE_PING:
            return

        session = VarInt()  # decode session id
        pos += session.decode(message[pos : pos + 10])

        sequence = VarInt()  # decode sequence number
        pos += sequence.decode(message[pos : pos + 10])

        self.Log.debug(
            "audio packet received from %i, sequence %i, type:%i, target:%i, length:%i",
            session.value,
            sequence.value,
            type,
            target,
            len(message),
        )

        terminator = False  # set to true if it's the last 10 ms audio frame for the packet (used with CELT codec)
        while (pos < len(message)) and not terminator:  # get the audio frames one by one
            if type == PYMUMBLE_AUDIO_TYPE_OPUS:
                varint_size = VarInt()  # OPUS use varint for the frame length

                pos += varint_size.decode(message[pos : pos + 10])
                frame_size = varint_size.value

                terminator = True  # OPUS packets have a single frame, the position may follow
                frame_size &= 0x1FFF  # 0x2000 marks the end of the speech
            else:
                (header,) = struct.unpack(
                    "!B", message[pos : pos + 1]
                )  # CELT length and terminator is encoded in a 1 byte int
                if not (header & 0b10000000):
                    terminator = True
                frame_size = header & 0b01111111
                pos += 1

            self.Log.debug(
                "Audio frame : time:%f, last:%s, size:%i, type:%i, target:%i, pos:%i",
                time.time(),
                str(terminator),
                frame_size,
                type,
                target,
                pos - 1,
            )

            if frame_size > 0:
                newsound = self._add_sound(
                    session.value, message[pos : pos + frame_size], sequence.value, type, target
                )
                if newsound is None:
                    return
                sequence.value += int(
                    round(newsound.duration / 1000 * 10)
                )  # add 1 sequence per 10ms of audio

            pos += frame_size  # go further in the packet, after the audio frame
        # TODO: get position info

    def set_application_string(self, string: str) -> None:
        """Set the application name, that can be viewed by other clients on the server"""
        self.application = string

    def set_loop_rate(self, rate: float) -> None:
        """Set the current main loop rate (pause per iteration)"""
        self.loop_rate = rate

    def get_loop_rate(self) -> float:
        """Get the current main loop rate (pause per iteration)"""
        return self.loop_rate

    def set_codec_profile(self, profile: str) -> None:
        """set the audio profile"""
        if profile in ["audio", "voip", "restricted_lowdelay"]:
            self.__opus_profile = profile
        else:
            raise ValueError("Unknown profile: " + str(profile))

    def get_codec_profile(self) -> str:
        """return the audio profile string"""
        return self.__opus_profile

    def set_receive_sound(self, value: bool) -> None:
        """Enable or disable the management of incoming sounds"""
        if value:
            self.receive_sound = True
        else:
            self.receive_sound = False

    def is_ready(self) -> None:
        """Wait for the connection to be completed, or to fail"""
        # callbacks run in the thread that completes it, waiting there would never end
        if self.mumble_thread is not threading.current_thread():
            self.ready.wait()

    def execute_command(self, cmd: Cmd, blocking: bool = True) -> None:
        """Create a command to be sent to the server.  To be used in the main thread"""
        self.is_ready()

        self.commands.append(cmd)
        if blocking and self.mumble_thread is not threading.current_thread():
            if not cmd.done.wait(PYMUMBLE_COMMAND_TIMEOUT):
                with contextlib.suppress(ValueError):  # already taken by the mumble thread
                    self.commands.remove(cmd)
                raise TimeoutError(
                    "no answer from the server after " + str(PYMUMBLE_COMMAND_TIMEOUT) + " sec"
                )

    # TODO: manage a timeout for blocking commands.  Currently, no command actually waits for the server to execute
    # The result of these commands should actually be checked against incoming server updates

    def treat_command(self, cmd: Cmd) -> None:
        """Send the awaiting commands to the server.  Used in the pymumble thread."""
        self.send_message(cmd.type, cmd.message)
        cmd.done.set()

    def get_max_message_length(self) -> int:
        return self.server_max_message_length

    def get_max_image_length(self) -> int:
        return self.server_max_image_message_length

    def my_channel(self) -> Channel:
        myself = cast("User", self.users.myself)  # None only before ServerSync
        return self.channels[myself["channel_id"]]

    def denial_type(self, n: int) -> str:
        return PermissionDenied.DenyType.Name(n)

    def stop(self) -> None:
        """Ask the thread to disconnect and end, join() waits for it"""
        self.stopping.set()  # only the thread closes the socket, it may be using it
