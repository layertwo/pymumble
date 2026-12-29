#!/usr/bin/python3
# This bot reads standard input and converts them to speech via espeak and
# sends them to server(of course after converting the wave format to s16le)
# A blank line to exit.
import subprocess as sp

import pymumble_py3
from pymumble_py3.constants import PYMUMBLE_CLBK_SOUNDRECEIVED

try:
    import readline  # optional
except ImportError:
    pass

server = "localhost"
nick = "Alice"
passwd = ""

mumble = pymumble_py3.Mumble(server, nick, password=passwd)
mumble.set_receive_sound(True)  # also needed to send
# incoming audio is stored until read, unless there is a callback
mumble.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, lambda user, soundchunk: None)
mumble.start()
mumble.is_ready()
s = " "
while s:
    s = input(") ")
    # converting text to speech
    command = ["espeak", "--stdout", s]
    wave_file = sp.Popen(command, stdout=sp.PIPE).stdout
    # converting the wave speech to pcm
    command = ["ffmpeg", "-i", "-", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"]
    sound = sp.Popen(command, stdout=sp.PIPE, stderr=sp.DEVNULL, stdin=wave_file).stdout.read()
    # sending speech to server
    mumble.sound_output.add_sound(sound)
