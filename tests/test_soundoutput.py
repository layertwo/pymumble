import socket
import struct
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from conftest import FakeMumble
from pymumble_py3 import soundoutput
from pymumble_py3.constants import *
from pymumble_py3.errors import CodecNotSupportedError
from pymumble_py3.soundoutput import SoundOutput


class OpusError(Exception):
    pass


class FakeEncoder:
    instances = []
    raise_error = False

    def __init__(self, rate, channels, profile):
        self.rate = rate
        self.channels = channels
        self.profile = profile
        self.bitrate = None
        self.calls = []
        FakeEncoder.instances.append(self)

    def encode(self, pcm, samples):
        self.calls.append((pcm, samples))
        if FakeEncoder.raise_error:
            raise OpusError()
        return b"\x01\x02"


@pytest.fixture
def fake_opus(monkeypatch):
    FakeEncoder.instances = []
    FakeEncoder.raise_error = False
    module = SimpleNamespace(Encoder=FakeEncoder, exceptions=SimpleNamespace(OpusError=OpusError))
    monkeypatch.setattr(soundoutput, "opuslib", module)


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 100.0

        def __call__(self):
            return self.now

    clock = Clock()
    monkeypatch.setattr(soundoutput, "time", clock)
    return clock


def make_output(audio_per_packet=0.02, bandwidth=50000, stereo=False):
    mumble = FakeMumble()
    mumble.Log = MagicMock()
    return SoundOutput(mumble, audio_per_packet, bandwidth, stereo=stereo)


def codec(opus=True):
    return SimpleNamespace(opus=opus)


def configured_output(clock, stereo=False, bandwidth=50000):
    output = make_output(stereo=stereo, bandwidth=bandwidth)
    output.set_default_codec(codec())
    return output


def test_init():
    output = make_output(stereo=True)
    assert output.channels == 2
    assert output.encoder is None
    assert output.codec_type is None
    assert output.get_audio_per_packet() == 0.02
    assert output.get_bandwidth() == 50000


def test_set_audio_per_packet():
    output = make_output()
    output.set_audio_per_packet(0.04)
    assert output.get_audio_per_packet() == 0.04


def test_create_encoder_opus(fake_opus):
    output = make_output()
    output.set_default_codec(codec())
    assert isinstance(output.encoder, FakeEncoder)
    assert output.encoder_framesize == 0.02
    assert output.codec_type == PYMUMBLE_AUDIO_TYPE_OPUS


def test_create_encoder_without_codec(fake_opus):
    output = make_output()
    assert output.create_encoder() == ()


def test_create_encoder_unsupported(fake_opus):
    output = make_output()
    output.codec = codec(opus=False)
    with pytest.raises(CodecNotSupportedError):
        output.create_encoder()


def test_bandwidth_tcp_and_udp():
    output = configured_output(None)
    # (20 IP + 3 frame overhead + 20 TCP + 6 tunnel) * 8 / 0.02 = 19600
    assert output.encoder.bitrate == 50000 - 19600

    output.mumble_object.udp_active = True
    output.set_bandwidth(40000)
    # (20 + 3 + 12) * 8 / 0.02 = 14000
    assert output.encoder.bitrate == 40000 - 14000


def test_bandwidth_without_encoder():
    output = make_output()
    output.set_bandwidth(40000)
    assert output.get_bandwidth() == 40000


def test_add_sound_odd_length(fake_opus):
    output = make_output()
    with pytest.raises(Exception):
        output.add_sound(b"\x00")


def test_add_sound_before_codec(fake_opus):
    output = make_output()
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [1920, 1920, 160]


def test_add_sound_splits(fake_opus):
    output = configured_output(None)
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [1920, 1920, 160]


def test_add_sound_merges_partial(fake_opus):
    output = configured_output(None)
    output.add_sound(b"\x00" * 1922)
    output.add_sound(b"\x00" * 100)
    assert [len(chunk) for chunk in output.pcm] == [1920, 102]


def test_add_sound_stereo(fake_opus):
    output = configured_output(None, stereo=True)
    output.add_sound(b"\x00" * 4000)
    assert [len(chunk) for chunk in output.pcm] == [3840, 160]


def test_buffer_size_and_clear(fake_opus):
    output = configured_output(None)
    output.add_sound(b"\x00" * 1920)
    assert output.get_buffer_size() == pytest.approx(0.02)
    output.clear_buffer()
    assert output.pcm == []


def test_send_audio_without_encoder(fake_opus):
    output = make_output()
    assert output.send_audio() == ()


def test_send_audio_without_audio(fake_opus):
    output = configured_output(None)
    assert output.send_audio() == ()


def test_send_audio_opus(fake_opus, clock):
    output = configured_output(clock)
    output.add_sound(b"\x00" * 1920)
    output.send_audio()

    sent = bytes(output.mumble_object.control_socket.sent)
    message_type, length = struct.unpack("!HL", sent[:6])
    assert message_type == PYMUMBLE_MSG_TYPES_UDPTUNNEL
    assert length == len(sent) - 6
    assert sent[6] == (PYMUMBLE_AUDIO_TYPE_OPUS << 5)
    assert output.encoder.calls[0][1] == 960


def test_send_audio_waits_between_packets(fake_opus, clock):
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


def test_send_audio_continuous_sequence(fake_opus, clock):
    output = configured_output(clock)
    output.sequence_start_time = clock.now - 0.5
    output.sequence = 40
    output.sequence_last_time = clock.now - 0.02
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 42


def test_send_audio_pause(fake_opus, clock):
    output = configured_output(clock)
    output.sequence_start_time = clock.now - 1.0
    output.sequence_last_time = clock.now - 0.05
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 100


def test_send_audio_resets_sequence(fake_opus, clock):
    output = configured_output(clock)
    output.sequence = 99
    output.sequence_start_time = clock.now - 10
    output.sequence_last_time = 0
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert output.sequence == 0


def test_send_audio_positional(fake_opus, clock):
    output = configured_output(clock)
    output.mumble_object.positional = (1.0, 2.0, 3.0)
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 6 + 1 + 1 + 3 + 12


def test_send_audio_pads_frame(fake_opus, clock):
    output = configured_output(clock)
    output.add_sound(b"\x00" * 100)
    output.send_audio()
    assert len(output.encoder.calls[0][0]) == 1920


def test_send_audio_encode_error(fake_opus, clock):
    output = configured_output(clock)
    FakeEncoder.raise_error = True
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert bytes(output.mumble_object.control_socket.sent)[8] == 0


def test_send_audio_partial_socket_send(fake_opus, clock):
    output = configured_output(clock)
    output.mumble_object.control_socket.send_chunk = 1
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 11


def test_send_audio_socket_error(fake_opus, clock):
    output = configured_output(clock)
    output.mumble_object.control_socket.send_error = True
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(socket.error):
        output.send_audio()


def test_send_audio_blocking_socket_send(fake_opus, clock, monkeypatch):
    output = configured_output(clock)
    output.mumble_object.control_socket.send_blocking = 1
    output.mumble_object.control_socket.send_chunk = 4
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], w, []))
    output.add_sound(b"\x00" * 1920)
    output.send_audio()
    assert len(output.mumble_object.control_socket.sent) == 11


def test_send_audio_socket_timeout(fake_opus, clock, monkeypatch):
    output = configured_output(clock)
    output.mumble_object.control_socket.send_blocking = 1
    monkeypatch.setattr("select.select", lambda r, w, x, timeout: ([], [], []))
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(socket.timeout):
        output.send_audio()


def test_send_audio_zero_write_raises(fake_opus, clock):
    output = configured_output(clock)
    output.mumble_object.control_socket.send_zero = True
    output.add_sound(b"\x00" * 1920)
    with pytest.raises(ConnectionError):
        output.send_audio()


def test_send_audio_celt(fake_opus, clock):
    output = configured_output(clock)
    output.codec_type = PYMUMBLE_AUDIO_TYPE_CELT_ALPHA
    output.encoder_framesize = 0.01
    output.audio_per_packet = 0.02
    output.add_sound(b"\x00" * 1920)
    output.send_audio()

    sent = bytes(output.mumble_object.control_socket.sent)
    assert sent[8] == 0x82  # first frame: length 2 + terminator bit
    assert sent[11] == 0x02  # second frame: length 2


def test_whisper(fake_opus):
    output = make_output()
    output.set_whisper(0)
    assert output.target == 0
    output.set_whisper(5)
    assert output.target == 2
    assert output.mumble_object.commands[-1].parameters == {"id": 2, "targets": [5]}
    output.set_whisper([1, 2], channel=True)
    assert output.target == 1
    assert output.mumble_object.commands[-1].parameters == {"id": 1, "targets": [1, 2]}


def test_remove_whisper(fake_opus):
    output = make_output()
    output.target = 2
    output.remove_whisper()
    assert output.target == 0
    assert output.mumble_object.commands[-1].parameters == {"id": 0, "targets": []}
