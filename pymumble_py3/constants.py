# -*- coding: utf-8 -*-

import platform
import sys
from enum import IntEnum

PYMUMBLE_VERSION = "1.7"

# ============================================================================
# Tunable parameters
# ============================================================================
PYMUMBLE_CONNECTION_RETRY_INTERVAL = 10  # in sec
PYMUMBLE_AUDIO_PER_PACKET = float(20) / 1000  # size of one audio packet in sec
PYMUMBLE_BANDWIDTH = 50 * 1000  # total outgoing bitrate in bit/seconds
PYMUMBLE_LOOP_RATE = (
    0.01  # pause done between two iteration of the main loop of the mumble thread, in sec
)
# should be small enough to manage the audio output, so smaller than PYMUMBLE_AUDIO_PER_PACKET

# ============================================================================
# Constants
# ============================================================================
PYMUMBLE_PROTOCOL_VERSION = (1, 5, 939)
PYMUMBLE_VERSION_STRING = "PyMumble %s" % PYMUMBLE_VERSION
PYMUMBLE_OS_STRING = "PyMumble %s" % PYMUMBLE_VERSION
PYMUMBLE_OS_VERSION_STRING = "Python %s - %s %s" % (
    sys.version,
    platform.system(),
    platform.release(),
)

PYMUMBLE_PING_DELAY = 10  # interval between 2 pings in sec
PYMUMBLE_UDP_PING_DELAY = 1  # interval between 2 pings over UDP, in sec
PYMUMBLE_UDP_MAX_UNANSWERED = 3  # audio goes over TCP after this many UDP pings without an answer
PYMUMBLE_UDP_RESYNC_DELAY = 5  # time without a readable UDP packet before asking for a new nonce

PYMUMBLE_SAMPLERATE = 48000  # in hz
PYMUMBLE_MIN_BITRATE = 500  # lowest bitrate that Opus accepts, in bit/seconds

PYMUMBLE_SEQUENCE_DURATION = float(10) / 1000  # in sec
PYMUMBLE_SEQUENCE_RESET_INTERVAL = 5  # in sec
PYMUMBLE_READ_BUFFER_SIZE = (
    4096  # how much bytes to read at a time from the control socket, in bytes
)
# the server drops audio packets over 1024 bytes; this leaves room for the other fields
PYMUMBLE_MAX_AUDIO_FRAME_SIZE = 1024 - 64
PYMUMBLE_SEND_TIMEOUT = 10  # how long to wait for a full socket buffer to drain, in sec
PYMUMBLE_COMMAND_TIMEOUT = 10  # how long to wait for the server to answer a command, in sec


# client connection state
class ConnectionState(IntEnum):
    """State of the control connection."""

    NOT_CONNECTED = 0
    AUTHENTICATING = 1
    CONNECTED = 2
    FAILED = 3


# Deprecated aliases; use ConnectionState.
PYMUMBLE_CONN_STATE_NOT_CONNECTED = ConnectionState.NOT_CONNECTED
PYMUMBLE_CONN_STATE_AUTHENTICATING = ConnectionState.AUTHENTICATING
PYMUMBLE_CONN_STATE_CONNECTED = ConnectionState.CONNECTED
PYMUMBLE_CONN_STATE_FAILED = ConnectionState.FAILED


# Mumble control message types
class MessageType(IntEnum):
    """Mumble control message types, as sent on the wire."""

    VERSION = 0
    UDPTUNNEL = 1
    AUTHENTICATE = 2
    PING = 3
    REJECT = 4
    SERVERSYNC = 5
    CHANNELREMOVE = 6
    CHANNELSTATE = 7
    USERREMOVE = 8
    USERSTATE = 9
    BANLIST = 10
    TEXTMESSAGE = 11
    PERMISSIONDENIED = 12
    ACL = 13
    QUERYUSERS = 14
    CRYPTSETUP = 15
    CONTEXTACTIONMODIFY = 16
    CONTEXTACTION = 17
    USERLIST = 18
    VOICETARGET = 19
    PERMISSIONQUERY = 20
    CODECVERSION = 21
    USERSTATS = 22
    REQUESTBLOB = 23
    SERVERCONFIG = 24


# Deprecated aliases; use MessageType.
PYMUMBLE_MSG_TYPES_VERSION = MessageType.VERSION
PYMUMBLE_MSG_TYPES_UDPTUNNEL = MessageType.UDPTUNNEL
PYMUMBLE_MSG_TYPES_AUTHENTICATE = MessageType.AUTHENTICATE
PYMUMBLE_MSG_TYPES_PING = MessageType.PING
PYMUMBLE_MSG_TYPES_REJECT = MessageType.REJECT
PYMUMBLE_MSG_TYPES_SERVERSYNC = MessageType.SERVERSYNC
PYMUMBLE_MSG_TYPES_CHANNELREMOVE = MessageType.CHANNELREMOVE
PYMUMBLE_MSG_TYPES_CHANNELSTATE = MessageType.CHANNELSTATE
PYMUMBLE_MSG_TYPES_USERREMOVE = MessageType.USERREMOVE
PYMUMBLE_MSG_TYPES_USERSTATE = MessageType.USERSTATE
PYMUMBLE_MSG_TYPES_BANLIST = MessageType.BANLIST
PYMUMBLE_MSG_TYPES_TEXTMESSAGE = MessageType.TEXTMESSAGE
PYMUMBLE_MSG_TYPES_PERMISSIONDENIED = MessageType.PERMISSIONDENIED
PYMUMBLE_MSG_TYPES_ACL = MessageType.ACL
PYMUMBLE_MSG_TYPES_QUERYUSERS = MessageType.QUERYUSERS
PYMUMBLE_MSG_TYPES_CRYPTSETUP = MessageType.CRYPTSETUP
PYMUMBLE_MSG_TYPES_CONTEXTACTIONMODIFY = MessageType.CONTEXTACTIONMODIFY
PYMUMBLE_MSG_TYPES_CONTEXTACTION = MessageType.CONTEXTACTION
PYMUMBLE_MSG_TYPES_USERLIST = MessageType.USERLIST
PYMUMBLE_MSG_TYPES_VOICETARGET = MessageType.VOICETARGET
PYMUMBLE_MSG_TYPES_PERMISSIONQUERY = MessageType.PERMISSIONQUERY
PYMUMBLE_MSG_TYPES_CODECVERSION = MessageType.CODECVERSION
PYMUMBLE_MSG_TYPES_USERSTATS = MessageType.USERSTATS
PYMUMBLE_MSG_TYPES_REQUESTBLOB = MessageType.REQUESTBLOB
PYMUMBLE_MSG_TYPES_SERVERCONFIG = MessageType.SERVERCONFIG

# callbacks names
PYMUMBLE_CLBK_CONNECTED = "connected"
PYMUMBLE_CLBK_DISCONNECTED = "disconnected"
PYMUMBLE_CLBK_CHANNELCREATED = "channel_created"
PYMUMBLE_CLBK_CHANNELUPDATED = "channel_updated"
PYMUMBLE_CLBK_CHANNELREMOVED = "channel_remove"
PYMUMBLE_CLBK_USERCREATED = "user_created"
PYMUMBLE_CLBK_USERUPDATED = "user_updated"
PYMUMBLE_CLBK_USERREMOVED = "user_removed"
PYMUMBLE_CLBK_SOUNDRECEIVED = "sound_received"
PYMUMBLE_CLBK_TEXTMESSAGERECEIVED = "text_received"
PYMUMBLE_CLBK_CONTEXTACTIONRECEIVED = "contextAction_received"
PYMUMBLE_CLBK_ACLRECEIVED = "acl_received"
PYMUMBLE_CLBK_PERMISSIONDENIED = "permission_denied"

PYMUMBLE_PERMISSION_WRITE = 1  # needed to read and change the ACL of a channel

# audio types
# first byte of a packet in the protobuf format of Mumble 1.5
PYMUMBLE_PROTOBUF_AUDIO = 0
PYMUMBLE_PROTOBUF_PING = 1

# first 3 bits of a packet in the older format
PYMUMBLE_AUDIO_TYPE_CELT_ALPHA = 0
PYMUMBLE_AUDIO_TYPE_PING = 1
PYMUMBLE_AUDIO_TYPE_SPEEX = 2
PYMUMBLE_AUDIO_TYPE_CELT_BETA = 3
PYMUMBLE_AUDIO_TYPE_OPUS = 4
PYMUMBLE_AUDIO_TYPE_OPUS_PROFILE = "audio"  # "voip"
