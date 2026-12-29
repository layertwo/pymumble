import array
import math
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock

import opuslib_next as opuslib
import pytest

from conftest import FakeMumble
from pymumble_py3 import soundqueue
from pymumble_py3.callbacks import CallBacks
from pymumble_py3.constants import PYMUMBLE_AUDIO_TYPE_OPUS, PYMUMBLE_CLBK_SOUNDRECEIVED
from pymumble_py3.mumble import Mumble
from pymumble_py3.soundqueue import SoundChunk, SoundQueue


class QueueMumble(FakeMumble):
    """FakeMumble plus the callbacks and log mock SoundQueue reads."""

    def __init__(self) -> None:
        super().__init__()
        self.callbacks = CallBacks()
        self.Log: Any = MagicMock()


class FakeDecoder:
    def __init__(self, *args: Any) -> None:
        self.pcm = b"\x00" * 8
        self.calls: list[tuple[bytes, int]] = []

    def decode(self, audio: bytes, size: int) -> bytes:
        self.calls.append((audio, size))
        return self.pcm


@pytest.fixture
def fake_opus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(soundqueue, "opuslib", SimpleNamespace(Decoder=FakeDecoder))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(soundqueue.time, "time", lambda: 0.0)


def make_queue() -> tuple[SoundQueue, QueueMumble]:
    mumble = QueueMumble()
    return SoundQueue(cast(Mumble, mumble)), mumble


def test_init_decoder(fake_opus: None) -> None:
    queue, _ = make_queue()
    assert isinstance(queue.decoders[PYMUMBLE_AUDIO_TYPE_OPUS], FakeDecoder)


def test_set_receive_sound(fake_opus: None) -> None:
    queue, _ = make_queue()
    queue.set_receive_sound(False)
    assert queue.receive_sound is False
    queue.set_receive_sound(True)
    assert queue.receive_sound is True


def test_add_disabled(fake_opus: None) -> None:
    queue, _ = make_queue()
    queue.set_receive_sound(False)
    assert queue.add(b"audio", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0) is None


def test_add_and_sort(fake_opus: None, clock: None) -> None:
    queue, _ = make_queue()
    first = queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert first is not None
    assert first.sequence == 1
    queue.add(b"b", 5, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    queue.add(b"c", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert [chunk.time for chunk in queue.queue] == [0.04, 0.0, 0.0]


def test_add_sorts_chunk_several_places_late(fake_opus: None, clock: None) -> None:
    queue, _ = make_queue()
    for sequence in (1, 5, 4, 3):
        queue.add(b"a", sequence, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    played = [chunk.sequence for chunk in iter(queue.get_sound, None)]
    assert played == [1, 3, 4, 5]


def test_new_speech_whose_first_packets_are_lost(
    fake_opus: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, _ = make_queue()
    now = 0.0
    monkeypatch.setattr(soundqueue.time, "time", lambda: now)
    for sequence in (2, 4):
        queue.add(b"a", sequence, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    now = 60.0
    for sequence in (4, 6):  # 0 and 2 are missing
        queue.add(b"a", sequence, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    times = [chunk.time for chunk in iter(queue.get_sound, None)]
    assert times == pytest.approx([0, 0.02, 60, 60.02])


def test_add_with_volume() -> None:
    """Also when the speech switches between the modes of Opus, which a decoder gain gets wrong"""
    plain, _ = make_queue()
    scaled, _ = make_queue()
    tone = array.array("h", (int(8000 * math.sin(i * math.pi / 48)) for i in range(960)))
    sequence = 0
    for application, bitrate in (("voip", 12000), ("audio", 96000)) * 2:
        encoder = opuslib.Encoder(48000, 1, application)
        encoder.bitrate = bitrate
        for volume in (4, 0.5, 1, 1e-30, 1e30, 0, -1, math.nan, math.inf):
            sequence += 1
            packet = encoder.encode(tone.tobytes(), 960)
            chunks = [
                queue.add(packet, sequence, PYMUMBLE_AUDIO_TYPE_OPUS, 3, *args)
                for queue, args in ((plain, ()), (scaled, (volume,)))
            ]
            samples, result = (array.array("h", chunk.pcm) for chunk in chunks if chunk)
            factor = volume if 0 < volume < math.inf else 1  # otherwise it is not set
            expected = [max(-32768, min(32767, sample * factor)) for sample in samples]
            assert result.tolist() == pytest.approx(expected, abs=1)


def test_add_with_callback(fake_opus: None, clock: None) -> None:
    queue, mumble = make_queue()
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, lambda *args: None)
    chunk = queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert chunk is not None
    assert len(queue.queue) == 0


def test_add_unknown_codec(fake_opus: None) -> None:
    queue, mumble = make_queue()
    assert queue.add(b"a", 1, 99, 0) is None
    mumble.Log.error.assert_called_once()


def test_add_decoding_error(fake_opus: None) -> None:
    queue, mumble = make_queue()
    decoder = MagicMock()
    decoder.decode.side_effect = ValueError("boom")
    queue.decoders[PYMUMBLE_AUDIO_TYPE_OPUS] = decoder
    assert queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0) is None
    mumble.Log.error.assert_called_once()


def test_is_sound(fake_opus: None, clock: None) -> None:
    queue, _ = make_queue()
    assert queue.is_sound() is False
    queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert queue.is_sound() is True


def test_get_sound_empty(fake_opus: None) -> None:
    queue, _ = make_queue()
    assert queue.get_sound() is None


def test_get_sound_whole(fake_opus: None, clock: None) -> None:
    queue, _ = make_queue()
    chunk = queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert queue.get_sound() is chunk
    assert not queue.is_sound()


def test_get_sound_partial(fake_opus: None, clock: None) -> None:
    queue, _ = make_queue()
    chunk = queue.add(b"a", 1, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert chunk is not None
    partial = queue.get_sound(0.00005)
    assert partial is not None
    assert len(partial.pcm) == 4
    assert chunk.size == 4
    assert queue.first_sound() is chunk


def test_first_sound_empty(fake_opus: None) -> None:
    queue, _ = make_queue()
    assert queue.first_sound() is None


def test_sound_chunk_defaults_timestamp_to_now(monkeypatch: pytest.MonkeyPatch) -> None:
    chunk = SoundChunk(b"\x00" * 20, 1, 20, 5.0, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    monkeypatch.setattr(soundqueue.time, "time", lambda: 1234.5)
    later = SoundChunk(b"\x00" * 20, 2, 20, 5.0, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    assert later.timestamp == 1234.5
    assert chunk.timestamp != later.timestamp


def test_sound_chunk_keeps_given_timestamp() -> None:
    chunk = SoundChunk(b"\x00" * 20, 1, 20, 5.0, PYMUMBLE_AUDIO_TYPE_OPUS, 0, 42.0)
    assert chunk.timestamp == 42.0


def test_sound_chunk_extract() -> None:
    chunk = SoundChunk(b"\x00" * 20, 1, 20, 5.0, PYMUMBLE_AUDIO_TYPE_OPUS, 0)
    partial = chunk.extract_sound(0.0001)
    assert len(partial.pcm) == 9
    assert partial.time == 5.0
    assert chunk.time == 5.0001
    assert chunk.size == 11
