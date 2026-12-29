import random
import socket
import struct
from types import SimpleNamespace
from typing import Any, Optional, cast
from unittest.mock import MagicMock

import pytest

from conftest import FakeMumble
from pymumble_py3 import soundoutput
from pymumble_py3.constants import (
    PYMUMBLE_AUDIO_TYPE_OPUS,
    PYMUMBLE_MSG_TYPES_UDPTUNNEL,
    MessageType,
)
from pymumble_py3.mumble import Mumble
from pymumble_py3.mumble_pb2 import CodecVersion, VoiceTarget
from pymumble_py3.mumble_udp_pb2 import Audio
from pymumble_py3.soundoutput import SoundOutput


class OpusError(Exception):
    pass


class FakeEncoder:
    instances: list["FakeEncoder"] = []
    raise_error = False

    def __init__(self, rate: int, channels: int, profile: str) -> None:
        self.rate = rate
        self.channels = channels
        self.profile = profile
        self.bitrate = None
        self.encoder_state = self
        self.calls: list[tuple[bytes, int]] = []
        FakeEncoder.instances.append(self)

    def encode(self, pcm: bytes, samples: int, max_size: int) -> bytes:
        self.calls.append((pcm, samples))
        if FakeEncoder.raise_error:
            raise OpusError()
        return b"\x01\x02"


@pytest.fixture
def fake_opus(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeEncoder.instances = []
    FakeEncoder.raise_error = False
    module = SimpleNamespace(
        Encoder=FakeEncoder,
        api=SimpleNamespace(encoder=SimpleNamespace(encode=FakeEncoder.encode)),
        exceptions=SimpleNamespace(OpusError=OpusError),
    )
    monkeypatch.setattr(soundoutput, "opuslib", module)


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(soundoutput, "time", clock)
    return clock


def make_output(
    audio_per_packet: float = 0.02, bandwidth: int = 50000, stereo: bool = False
) -> SoundOutput:
    mumble = FakeMumble()
    mumble.Log = MagicMock()
    return SoundOutput(cast(Mumble, mumble), audio_per_packet, bandwidth, stereo=stereo)


def codec(opus: bool = True) -> CodecVersion:
    return CodecVersion(opus=opus)


def configured_output(
    clock: Optional[Clock], stereo: bool = False, bandwidth: int = 50000
) -> SoundOutput:
    output = make_output(stereo=stereo, bandwidth=bandwidth)
    output.set_default_codec(codec())
    return output


def encoder_of(output: SoundOutput) -> FakeEncoder:
    assert output.encoder is not None
    return cast(FakeEncoder, output.encoder)


def test_init() -> None:
    output = make_output(stereo=True)
    assert output.channels == 2
    assert output.encoder is None
    assert output.codec_type is None
    assert output.get_audio_per_packet() == 0.02
    assert output.get_bandwidth() == 50000


def test_set_audio_per_packet() -> None:
    output = make_output()
    output.set_audio_per_packet(0.04)
    assert output.get_audio_per_packet() == 0.04


def test_create_encoder_opus(fake_opus: None) -> None:
    output = make_output()
    output.set_default_codec(codec())
    assert isinstance(encoder_of(output), FakeEncoder)
    assert output.encoder_framesize == 0.02
    assert output.codec_type == PYMUMBLE_AUDIO_TYPE_OPUS


def test_create_encoder_without_codec(fake_opus: None) -> None:
    output = make_output()
    output.create_encoder()
    assert output.encoder is None


def test_opus_turned_off_and_on_again(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.set_default_codec(codec(opus=False))
    cast(MagicMock, output.Log.error).assert_called_once()
    output.add_sound(b"\x00" * 1920)
    output.set_audio_per_packet(0.02)
    output.send_audio()
    assert not output.mumble_object.control_socket.sent
    assert output.get_buffer_size() == 0.02

    output.set_default_codec(codec())
    output.send_audio()
    assert output.mumble_object.control_socket.sent
    assert output.get_buffer_size() == 0


def test_bandwidth_below_the_overhead() -> None:
    """Real encoder: going from UDP to TCP must not fail because of the larger overhead"""
    output = configured_output(None, bandwidth=16000)
    assert output.encoder is not None
    assert output.encoder.bitrate == 500


def test_bandwidth_tcp_and_udp() -> None:
    output = configured_output(None)
    # (20 IP + 3 frame overhead + 20 TCP + 6 tunnel) * 8 / 0.02 = 19600
    assert encoder_of(output).bitrate == 50000 - 19600

    output.mumble_object.udp_active = True
    output.set_bandwidth(40000)
    # (20 + 3 + 12) * 8 / 0.02 = 14000
    assert encoder_of(output).bitrate == 40000 - 14000


def test_bandwidth_without_encoder() -> None:
    output = make_output()
    output.set_bandwidth(40000)
    assert output.get_bandwidth() == 40000


def test_add_sound_odd_length(fake_opus: None) -> None:
    output = make_output()
    with pytest.raises(Exception):
        output.add_sound(b"\x00")


def test_add_sound_before_codec(fake_opus: None) -> None:
    output = make_output()
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [1920, 1920, 160]


def test_add_sound_splits(fake_opus: None) -> None:
    output = configured_output(None)
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [1920, 1920, 160]


def test_add_sound_merges_partial(fake_opus: None) -> None:
    output = configured_output(None)
    output.add_sound(b"\x00" * 1922)
    output.add_sound(b"\x00" * 100)
    assert [len(chunk) for chunk in output.pcm] == [1920, 102]


def test_add_sound_stereo(fake_opus: None) -> None:
    output = configured_output(None, stereo=True)
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [3840, 160]


def test_buffer_size_and_clear(fake_opus: None) -> None:
    output = configured_output(None)
    output.add_sound(b"\x00" * 1920)
    assert output.get_buffer_size() == pytest.approx(0.02)
    output.clear_buffer()
    assert output.pcm == []


def test_send_audio_without_encoder(fake_opus: None) -> None:
    output = make_output()
    output.send_audio()
    assert output.mumble_object.control_socket.sent == bytearray()


def test_send_audio_without_audio(fake_opus: None) -> None:
    output = configured_output(None)
    output.send_audio()
    assert output.mumble_object.control_socket.sent == bytearray()


def test_send_audio_opus(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.target = 2
    output.add_sound(b"\x00" * 1920)
    output.send_audio()

    sent = bytes(output.mumble_object.control_socket.sent)
    message_type, length = struct.unpack("!HL", sent[:6])
    assert message_type == PYMUMBLE_MSG_TYPES_UDPTUNNEL
    assert length == len(sent) - 6
    assert sent[6] == (PYMUMBLE_AUDIO_TYPE_OPUS << 5) | 2
    assert encoder_of(output).calls[0][1] == 960


def test_send_audio_waits_between_packets(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    sent_length = len(output.mumble_object.control_socket.sent)

    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == sent_length

    clock.now += 0.02
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) > sent_length


def test_send_audio_continuous_sequence(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.sequence_start_time = clock.now - 0.5
    output.sequence = 40
    output.sequence_last_time = clock.now - 0.02
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 42


def test_send_audio_pause(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.sequence_start_time = clock.now - 1.0
    output.sequence_last_time = clock.now - 0.05
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 100


def test_send_audio_resets_sequence(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.sequence = 99
    output.sequence_start_time = clock.now - 10
    output.sequence_last_time = 0
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 0


def test_send_audio_positional(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.mumble_object.positional = (1.0, 2.0, 3.0)
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 6 + 1 + 1 + 3 + 12


@pytest.mark.parametrize("position", [None, (1.0, 2.0, 3.0)])
def test_send_audio_protobuf(
    fake_opus: None, clock: Clock, position: Optional[tuple[float, float, float]]
) -> None:
    output = configured_output(clock)
    mumble = cast(FakeMumble, output.mumble_object)
    mumble.protobuf_audio = True
    output.mumble_object.positional = position
    output.target = 2
    output.add_sound(b"\x00" * 1920 * 2)
    output.send_audio()
    mumble.control_socket.sent.clear()
    clock.now += 0.02
    output.send_audio()

    packet = bytes(mumble.control_socket.sent[6:])
    assert packet[0] == 0
    audio = Audio.FromString(packet[1:])
    assert audio.WhichOneof("Header") == "target"
    assert audio.target == 2
    assert audio.frame_number == 2  # in units of 10 ms
    assert audio.opus_data == b"\x01\x02"
    assert tuple(audio.positional_data) == (position or ())


@pytest.mark.parametrize("calls_before", [0, 1])
def test_buffer_cleared_by_another_thread(
    fake_opus: None, monkeypatch: pytest.MonkeyPatch, calls_before: int
) -> None:
    output = configured_output(None)
    calls = 0

    def clearing_clock() -> float:
        nonlocal calls
        if calls == calls_before:
            output.clear_buffer()
        calls += 1
        return 100.0

    monkeypatch.setattr(soundoutput, "time", clearing_clock)
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert calls > calls_before
    assert output.pcm == []


def test_send_audio_pads_frame(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.add_sound(b"\x00" * 100)
    output.send_audio()
    assert len(encoder_of(output).calls[0][0]) == 1920


@pytest.mark.parametrize("protobuf", [False, True])
@pytest.mark.parametrize("audio_per_packet", [0.02, 0.06, 0.12])
def test_send_audio_fits_the_packets_the_server_accepts(
    audio_per_packet: float, protobuf: bool
) -> None:
    output = make_output(audio_per_packet, bandwidth=558000)  # default limit of the server
    output.mumble_object.protobuf_audio = protobuf
    output.mumble_object.positional = (1.0, 2.0, 3.0)
    output.set_default_codec(codec())
    output.add_sound(random.Random(0).randbytes(int(audio_per_packet * 48000) * 2))
    output.send_audio()
    header_size = 6
    size = len(cast(FakeMumble, output.mumble_object).control_socket.sent) - header_size
    assert 900 < size <= 1024 - 32  # the server adds fields before it sends the packet on


def test_send_audio_encode_error(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    FakeEncoder.raise_error = True
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert bytes(output.mumble_object.control_socket.sent)[8] == 0


def test_send_audio_partial_socket_send(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.mumble_object.control_socket.send_chunk = 1
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 11


def test_send_audio_socket_error(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.mumble_object.control_socket.send_error = True
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(socket.error):
        output.send_audio()


def test_send_audio_blocking_socket_send(
    fake_opus: None, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = configured_output(clock)
    output.mumble_object.control_socket.send_blocking = 1
    output.mumble_object.control_socket.send_chunk = 4
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], w, []))
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 11


def test_send_audio_socket_timeout(
    fake_opus: None, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = configured_output(clock)
    output.mumble_object.control_socket.send_blocking = 1
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], [], []))
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(socket.timeout):
        output.send_audio()


def test_send_audio_zero_write_raises(fake_opus: None, clock: Clock) -> None:
    output = configured_output(clock)
    output.mumble_object.control_socket.send_zero = True
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(ConnectionError):
        output.send_audio()


def assert_whisper(mumble: FakeMumble, **fields: Any) -> None:
    assert mumble.last_command() == (MessageType.VOICETARGET, VoiceTarget(**fields))


def test_whisper(fake_opus: None) -> None:
    output = make_output()
    mumble = cast(FakeMumble, output.mumble_object)
    output.set_whisper(0)
    assert output.target == 0
    output.set_whisper(5)
    assert output.target == 2
    assert_whisper(mumble, id=2, targets=[{"session": [5]}])
    output.set_whisper([5, 6])
    assert_whisper(mumble, id=2, targets=[{"session": [5]}, {"session": [6]}])
    output.set_whisper([1, 2], channel=True)
    assert output.target == 1
    assert_whisper(mumble, id=1, targets=[{"channel_id": 1}])  # a single channel is supported
    output.set_whisper(0, channel=True)  # the root channel
    assert_whisper(mumble, id=1, targets=[{"channel_id": 0}])


def test_remove_whisper(fake_opus: None) -> None:
    output = make_output()
    mumble = cast(FakeMumble, output.mumble_object)
    output.target = 2
    output.remove_whisper()
    assert output.target == 0
    assert_whisper(mumble, id=0)
