import contextlib
import socket
from time import monotonic
from typing import TYPE_CHECKING, Optional

from google.protobuf.message import DecodeError

from pymumble_py3.constants import (
    PYMUMBLE_AUDIO_TYPE_PING,
    PYMUMBLE_PROTOBUF_PING,
    PYMUMBLE_UDP_MAX_UNANSWERED,
    PYMUMBLE_UDP_PING_DELAY,
    PYMUMBLE_UDP_RESYNC_DELAY,
    MessageType,
)
from pymumble_py3.crypto import (
    AES_BLOCK_SIZE,
    CryptStateOCB2,
    DecryptFailedException,
    EncryptFailedException,
)
from pymumble_py3.mumble_pb2 import CryptSetup
from pymumble_py3.mumble_udp_pb2 import Ping
from pymumble_py3.tools import InvalidVarInt, VarInt

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


class UdpAudio:
    """
    Encrypted audio over UDP, used as long as the server answers the pings sent this way.
    Only the Mumble thread uses it.
    """

    def __init__(self, mumble_object: "Mumble") -> None:
        self.mumble_object = mumble_object
        self.crypt = CryptStateOCB2()
        self.socket: Optional[socket.socket] = None  # None until the server sends the key

        self.next_ping = 0.0
        self.unanswered = 0  # pings sent since the last answer
        self.pings = 0  # answered pings
        self.ping_average = 0.0  # in ms

        self.resyncs = 0
        self.last_good = 0.0  # time of the last packet that could be decrypted
        self.last_request = 0.0  # time of the last resync request

    def setup(self, message: CryptSetup) -> None:
        """Handle the key from the server, its new nonce, or its request for ours"""
        if message.key:
            if {len(message.key), len(message.client_nonce), len(message.server_nonce)} == {
                AES_BLOCK_SIZE
            }:
                self.crypt.set_key(message.key, message.client_nonce, message.server_nonce)
                self._open()
        elif self.socket is None:
            return
        elif message.HasField("server_nonce"):
            if len(message.server_nonce) == AES_BLOCK_SIZE:
                self.crypt.decrypt_iv = message.server_nonce
                self.resyncs += 1
        else:
            answer = CryptSetup(client_nonce=bytes(self.crypt.encrypt_iv))
            self.mumble_object.send_message(MessageType.CRYPTSETUP, answer)

    def _open(self) -> None:
        """Open a socket to the address and port of the control connection"""
        self.close()
        control_socket = self.mumble_object.control_socket
        try:
            udp_socket = socket.socket(control_socket.family, socket.SOCK_DGRAM)
            udp_socket.setblocking(False)
            udp_socket.connect(control_socket.getpeername())
        except OSError as error:
            self.mumble_object.Log.debug("no UDP audio: %s", error)
            return
        self.socket = udp_socket
        self.last_good = monotonic()

    def close(self) -> None:
        if self.socket is not None:
            self.socket.close()
            self.socket = None
        self._set_active(False)

    def _set_active(self, active: bool) -> None:
        """Choose between UDP and TCP for the outgoing audio"""
        if active == self.mumble_object.udp_active:
            return
        self.mumble_object.udp_active = active
        self.mumble_object.Log.debug("audio goes over %s", "UDP" if active else "TCP")
        if self.mumble_object.sound_output:  # the overhead per packet is different
            self.mumble_object.sound_output.set_bandwidth(self.mumble_object.bandwidth)

    def ping(self) -> None:
        """Ping the server when it is time, and go back to TCP if it stopped answering"""
        now = monotonic()
        if self.socket is None or now < self.next_ping:
            return
        self.next_ping = now + PYMUMBLE_UDP_PING_DELAY

        timestamp = int(now * 1000)
        if self.mumble_object.protobuf_audio:
            packet = bytes([PYMUMBLE_PROTOBUF_PING]) + Ping(timestamp=timestamp).SerializeToString()
        else:
            packet = bytes([PYMUMBLE_AUDIO_TYPE_PING << 5]) + VarInt(timestamp).encode()
        if self.unanswered == PYMUMBLE_UDP_MAX_UNANSWERED:
            self._set_active(False)
            # the server sends us audio over TCP after getting any audio packet that way
            self.mumble_object.send_tunnel(packet)
        self.unanswered += 1
        self.send(packet)

    def send(self, packet: bytes) -> bool:
        """Send an audio packet, return False if it must go over TCP instead"""
        if self.socket is None:
            return False
        try:
            encrypted = self.crypt.encrypt(packet)
        except EncryptFailedException:  # rare content that OCB2 cannot protect
            return False
        with contextlib.suppress(OSError):  # lost, the pings tell if that goes on
            self.socket.send(encrypted)
        return True

    def receive(self) -> None:
        """Read one packet from the server"""
        if self.socket is None:
            return
        try:
            encrypted = self.socket.recv(2048)
        except OSError:  # nothing to read, or the system reports an earlier packet as lost
            return
        if len(encrypted) < 5:  # 4 bytes of encryption header, then the message
            return

        try:
            packet = bytes(self.crypt.decrypt(encrypted, len(encrypted) - 4))
        except DecryptFailedException:
            self._request_resync()
            return
        self.last_good = monotonic()

        if self.mumble_object.protobuf_audio:
            is_ping = packet[0] == PYMUMBLE_PROTOBUF_PING
        else:
            is_ping = packet[0] >> 5 == PYMUMBLE_AUDIO_TYPE_PING
        if is_ping:
            self._ping_answered(packet)
        else:
            self.mumble_object.sound_received(packet)

    def _ping_answered(self, packet: bytes) -> None:
        try:
            if self.mumble_object.protobuf_audio:
                sent = Ping.FromString(packet[1:]).timestamp
            else:
                varint = VarInt()
                varint.decode(packet[1:])
                sent = varint.value
        except (DecodeError, InvalidVarInt):
            return
        self.pings += 1
        self.ping_average += (monotonic() * 1000 - sent - self.ping_average) / self.pings
        self.unanswered = 0
        self._set_active(True)

    def _request_resync(self) -> None:
        """Ask for the nonce of the server if nothing could be decrypted for a while"""
        now = monotonic()
        if now - max(self.last_good, self.last_request) > PYMUMBLE_UDP_RESYNC_DELAY:
            self.last_request = now
            self.mumble_object.send_message(MessageType.CRYPTSETUP, CryptSetup())
