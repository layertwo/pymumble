# -*- coding: utf-8 -*-
import math
import time
from array import array
from bisect import insort_left
from collections import deque
from threading import Lock
from typing import TYPE_CHECKING, Optional

import opuslib_next as opuslib

from pymumble_py3.constants import (
    PYMUMBLE_AUDIO_TYPE_OPUS,
    PYMUMBLE_CLBK_SOUNDRECEIVED,
    PYMUMBLE_READ_BUFFER_SIZE,
    PYMUMBLE_SAMPLERATE,
    PYMUMBLE_SEQUENCE_DURATION,
    PYMUMBLE_SEQUENCE_RESET_INTERVAL,
)

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


class SoundQueue:
    """
    Per user storage of received audio frames
    Takes care of the decoding of the received audio
    """

    def __init__(self, mumble_object: "Mumble") -> None:
        self.mumble_object = mumble_object

        self.queue: deque[SoundChunk] = deque()
        self.start_sequence = 0
        self.start_time = 0.0

        self.receive_sound = True

        self.lock = Lock()

        # to be sure, create every supported decoders for all users
        # sometime, clients still use a codec for a while after server request another...
        self.decoders: dict[int, opuslib.Decoder] = {
            PYMUMBLE_AUDIO_TYPE_OPUS: opuslib.Decoder(PYMUMBLE_SAMPLERATE, 1)
        }

    def set_receive_sound(self, value: bool) -> None:
        """Define if received sounds must be kept or discarded in this specific queue (user)"""
        if value:
            self.receive_sound = True
        else:
            self.receive_sound = False

    def add(
        self, audio: bytes, sequence: int, type: int, target: int, volume: float = 1
    ) -> "Optional[SoundChunk]":
        """Add a new audio frame to the queue, after decoding"""
        if not self.receive_sound:
            return None

        try:
            with self.lock:
                pcm = self.decoders[type].decode(audio, PYMUMBLE_READ_BUFFER_SIZE)
                # 0 means not set; the decoder has a gain, but clicks when the Opus mode changes
                if volume != 1 and 0 < volume < math.inf:
                    scaled = (max(-32768, min(32767, s * volume)) for s in array("h", pcm))
                    pcm = array("h", map(int, scaled)).tobytes()

                now = time.time()
                # calculating position in current sequence
                calculated_time = (
                    self.start_time + (sequence - self.start_sequence) * PYMUMBLE_SEQUENCE_DURATION
                )
                if (
                    not self.start_sequence
                    or sequence <= self.start_sequence
                    # it started again, but its first packets got lost
                    or calculated_time < now - PYMUMBLE_SEQUENCE_RESET_INTERVAL
                ):
                    self.start_time = calculated_time = now
                    self.start_sequence = sequence

                newsound = SoundChunk(pcm, sequence, len(pcm), calculated_time, type, target)

                if not self.mumble_object.callbacks.get_callback(PYMUMBLE_CLBK_SOUNDRECEIVED):
                    # newest on the left; sorted by time as chunks can arrive out of order
                    insort_left(self.queue, newsound, key=lambda chunk: -chunk.time)

                return newsound
        except KeyError:
            self.mumble_object.Log.error("Codec not supported (audio packet type {0})".format(type))
        except Exception as e:
            self.mumble_object.Log.error(
                "error while decoding audio. sequence:{seq}, type:{type}. {error}".format(
                    seq=sequence, type=type, error=str(e)
                )
            )
        return None

    def is_sound(self) -> bool:
        """Boolean to check if there is a sound frame in the queue"""
        if len(self.queue) > 0:
            return True
        else:
            return False

    def get_sound(self, duration: Optional[float] = None) -> "Optional[SoundChunk]":
        """Return the first sound of the queue and discard it"""
        with self.lock:
            first = self.first_sound()
            if first is None:
                return None
            if duration is None or first.duration <= duration:
                return self.queue.pop()
            return first.extract_sound(duration)

    def first_sound(self) -> "Optional[SoundChunk]":
        """Return the first sound of the queue, but keep it"""
        if len(self.queue) > 0:
            return self.queue[-1]
        else:
            return None


class SoundChunk:
    """
    Object that contains the actual audio frame, in PCM format"""

    def __init__(
        self,
        pcm: bytes,
        sequence: int,
        size: int,
        calculated_time: float,
        type: int,
        target: int,
        timestamp: Optional[float] = None,
    ) -> None:
        self.timestamp = (
            time.time() if timestamp is None else timestamp
        )  # measured time of arrival of the sound
        self.time = calculated_time  # calculated time of arrival of the sound (based on sequence)
        self.pcm = pcm  # audio data
        self.sequence = sequence  # sequence of the packet
        self.size = size  # size
        self.duration = float(size) / 2 / PYMUMBLE_SAMPLERATE  # duration in sec
        self.type = type  # type of the audio (codec)
        self.target = target  # target of the audio

    def extract_sound(self, duration: float) -> "SoundChunk":
        """Extract part of the chunk, leaving a valid chunk for the remaining part"""
        size = int(duration * 2 * PYMUMBLE_SAMPLERATE)
        result = SoundChunk(
            self.pcm[:size], self.sequence, size, self.time, self.type, self.target, self.timestamp
        )

        self.pcm = self.pcm[size:]
        self.duration -= duration
        self.time += duration
        self.size -= size

        return result
