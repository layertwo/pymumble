# pymumble

[![Build Status](https://github.com/layertwo/pymumble/actions/workflows/ci.yml/badge.svg)](https://github.com/layertwo/pymumble/actions/workflows/ci.yml)

A Python library that acts as a Mumble client: it connects to a Mumble server (murmur), tracks users and channels, and sends and receives text and audio. Use it to write bots.

The API is described in [API.md](./API.md).

## Requirements

- Python 3.11 or newer. CI covers 3.11 through 3.15.
- The `libopus` system library. `import pymumble_py3` fails without it, even for bots that do not use audio.
  - Debian/Ubuntu: `apt install libopus0`
  - macOS: `brew install opus`

## Installation

```sh
pip install git+https://github.com/layertwo/pymumble
```

or, in a project managed with [uv](https://docs.astral.sh/uv/):

```sh
uv add git+https://github.com/layertwo/pymumble
```

The package is named `pymumble` and the module is `pymumble_py3`.

## Getting started

This bot sends every text message back to its author:

```python
import pymumble_py3
from pymumble_py3.constants import PYMUMBLE_CLBK_TEXTMESSAGERECEIVED


def on_text(message):
    author = mumble.users.get(message.actor)  # None if the author is not a connected user
    if author:
        author.send_text_message(message.message)


mumble = pymumble_py3.Mumble("localhost", "EchoBot", password="")
mumble.callbacks.set_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, on_text)
mumble.start()
mumble.is_ready()  # wait for the login to finish
mumble.join()
```

- **Audio:** call `mumble.set_receive_sound(True)` before `start()`, to send audio as well as to receive it. Without it, `mumble.sound_output` is `None`.
- **Certificates:** the server certificate is not checked by default, and a warning says so. Pass `verify_mode=ssl.CERT_REQUIRED` to check it.

More examples:

- [`echobot.py`](./examples/echobot.py) repeats what it hears.
- [`music_bot.py`](./examples/music_bot.py) plays a file. It needs `ffmpeg`.
- [`talking_bot.py`](./examples/talking_bot.py) says what you type. It needs `espeak` and `ffmpeg`.
- [`audio-only_client.py`](./examples/audio-only_client.py) uses your microphone and speakers. It needs PyAudio.

## Features

- Speaks the Mumble 1.4 protocol (advertises version 1.4.287) over TLS 1.2 or newer
- Logs in with a password, a client certificate (`certfile`, `keyfile`) and access tokens (`tokens`)
- Sends and receives Opus audio, over UDP with TCP as the fallback; outgoing audio can be stereo
- Whispers to users or to a channel
- Tracks users and channels, including comments, images and descriptions
- Sends text messages to users and channels
- Mutes, deafens, moves, registers, kicks and bans users
- Creates, edits, links and removes channels, and sets channel listeners
- Reads channel ACLs and edits the members of ACL groups
- Calls your functions on server events
- Reconnects automatically if asked to

### Not supported

- The audio packet format of Mumble 1.5. Servers convert the older one that is used.
- Codecs other than Opus
- The position sent with incoming audio
- Editing ACL rules, the ban list and the list of registered users

## How it works

`Mumble` is a thread. Once started, it connects to the server and runs a loop that sends pings, queued commands and outgoing audio, then waits up to `loop_rate` seconds (0.01 by default) for incoming messages.

- Callbacks run in this thread. Keep them short, or audio will stutter. An exception in a callback is logged and the thread goes on.
- Methods that change something on the server, such as `User.mute()` or `Channel.move_in()`, wait until the message is sent, not until the server has applied it. They raise `TimeoutError` if that takes more than 10 seconds. Called from a callback, they only queue the message and return.
- Users and channels are announced during login, before `PYMUMBLE_CLBK_CONNECTED`. Messages queued by a callback at that point are sent once the login is complete, and `mumble.users.myself` is not known yet.
- The thread ends when the connection is lost, unless `reconnect=True`. It then tries again every 10 seconds, with new `users`, `channels` and `sound_output` objects.
- With `reconnect=True`, a rejected login is tried again if it may pass later, for example because the server is full. A wrong password, an invalid user name, a missing certificate or an incompatible version ends the thread.
- The thread also ends when the thread that created the `Mumble` object ends.

`mumble.is_alive()` tells whether the thread is running.

## Development

Dependencies are managed with [uv](https://docs.astral.sh/uv/) and locked in `uv.lock`.

- `uv sync`: install the dependencies into `.venv`
- `uv run pytest tests`: run the test suite, which requires 100% coverage
- `uv run mypy`: check the types
- `uv build`: build the sdist and wheel into `dist/`

[AGENTS.md](./AGENTS.md) describes the code layout, the conventions and how to regenerate the protobuf module.

## Applications using pymumble

- [Botamusique](https://github.com/azlux/botamusique) (archived)
- [MumbleRadioPlayer](https://github.com/azlux/MumbleRadioPlayer) (archived)
- [Abot](https://github.com/ranomier/pymumble-abot)
- [MumbleRecbot](https://github.com/Robert904/mumblerecbot)

## Thanks

- [@Robert904](https://github.com/Robert904) for the initial pymumble implementation
- [@azlux](https://github.com/azlux) for maintaining `pymumble`
- [@raylu](https://github.com/raylu) for making `pymumble` speak into channels
- [@schlarpc](https://github.com/schlarpc) for fixes on buffer

## License

[GPL-3.0-or-later](./LICENSE)
