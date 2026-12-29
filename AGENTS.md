# AGENTS.md

Guidance for coding agents working in this repository.

## Layout

- `pymumble_py3/`: the library.
  - `mumble.py`: the `Mumble` thread, which connects, runs the main loop and dispatches server messages.
  - `messages.py`: `Cmd`, a protobuf message queued for that thread.
  - `users.py`, `channels.py`, `acl.py`: server state, and the methods that ask the server to change it.
  - `soundqueue.py` (incoming) and `soundoutput.py` (outgoing): the audio path.
  - `callbacks.py`, `constants.py`, `errors.py`, `tools.py`: event callbacks, constants and enums, exceptions, varints and socket sending.
  - `udp.py`, `crypto.py`: audio over UDP and its OCB2 encryption.
- `proto/mumble.proto`: unmodified copy of `src/Mumble.proto` from [mumble-voip/mumble](https://github.com/mumble-voip/mumble).
- `proto/mumble_udp.proto`: unmodified copy of `src/MumbleUDP.proto`, the audio and ping packets of Mumble 1.5.
- `pymumble_py3/mumble_pb2.py`, `mumble_udp_pb2.py` and their `.pyi`: generated from them by protoc; do not edit by hand. Use the protoc release that matches the `protobuf` pin (protoc 37.1 for protobuf 7.37.1).
- `tests/`: pytest, no external server required. `conftest.py` holds the fake socket and the fake `Mumble`.
- `integration/`: pytest against real Mumble servers, which the `integration` job in `ci.yml` starts as services. Also runs the README example and the bots in `examples/`, except the PyAudio one.
- `examples/`: bots that need a server; not part of the package and not covered by the tests in `tests/`.
- `API.md`: the public API. Update it when the API changes.

## Commands

```sh
uv sync                                  # create .venv and install deps + dev group
uv run pytest tests                      # test suite with the coverage gate
uv run pytest --no-cov tests/test_x.py   # part of the suite; the gate fails on partial runs
uv build                                 # sdist + wheel into dist/

# the other checks CI runs
uv run black --check pymumble_py3/ tests/ integration/ examples/
uv run isort --check-only pymumble_py3/ tests/ integration/ examples/
uv run flake8 pymumble_py3/ tests/ integration/
uv run mypy

# regenerate mumble_pb2.py, mumble_udp_pb2.py and their .pyi
protoc -I proto --python_out=pymumble_py3 --pyi_out=pymumble_py3 mumble.proto mumble_udp.proto
perl -ni -e 'print unless /^\s*None: /' pymumble_py3/mumble_pb2.pyi  # Reject.RejectType.None is not valid Python
uv run black pymumble_py3 && uv run isort pymumble_py3
```

Dependencies live in `pyproject.toml` and are locked in `uv.lock`. Use `uv add` / `uv remove` so the lock stays in sync, and commit the lock; CI installs with `--locked`. Renovate opens the update PRs. There is no `setup.py` or `requirements.txt`.

`uv run pytest tests` measures coverage and fails below 100%, branches included. CI runs on Python 3.11 through 3.15 and posts the coverage as a PR comment.

To run the integration tests locally, start the two servers of the `integration` job with the same settings, then pass the name of the main one, which a test restarts, and its version, such as `v1.5.939`:

```sh
MUMBLE_CONTAINER=<name> MUMBLE_VERSION=<version> uv run pytest integration -n0 --no-cov
```

## Releasing

The version comes from `PYMUMBLE_VERSION` in `pymumble_py3/constants.py`, which `pyproject.toml` reads dynamically. Bump it there.

## Conventions

- The default branch is `mainline`.
- Conventional Commits, one commit per PR; follow-up fixes are amended and pushed with `--force-with-lease`.
- Keep comments to two lines. Say why, not what.
- black and isort format everything, with 100-column lines. Every function in `pymumble_py3/`, `tests/` and `integration/` is typed; mypy checks it.
- `README.md`, `API.md` and `LICENSE` use CRLF line endings. Keep them when editing with a script.
- Mumble TLS uses `_wrap_socket()` with a TLSv1.2 minimum and `ssl.CERT_NONE` by default (`mumble.py`). Do not reintroduce `ssl.wrap_socket()`; it no longer exists.

## Things that bite

### Threads

- `is_ready()` returns `None` once the login succeeds or fails, or the thread ends. Check `mumble.connected == ConnectionState.CONNECTED` to know which. It blocks forever before `start()`, and returns at once in the `Mumble` thread.
- Callbacks run in the `Mumble` thread. `Users.update()`, `Channels.update()` and the `remove()` methods also hold their non-reentrant `lock` while calling them.
- `call_callback()` logs an exception raised by a callback and goes on with the next function.
- `execute_command()` waits until the message is sent, not until the server answers. In the `Mumble` thread it only queues the message, which `loop()` sends once connected.
- An ACL message replaces the whole ACL of a channel, and the server does not announce changes. It reports only missing permission, not dropped messages or unknown user ids. The `ACL` methods therefore run in `Mumble.acl_worker`, one at a time and with a new worker for each connection: request the ACL, send it back changed, and request it again to check. The worker waits for answers, so never wait for it in the `Mumble` thread.
- The server silently drops ACL, text and some other messages beyond a burst of 5 and then 1 per second (`messageburst`, `messagelimit`). CI raises both limits, so test such code with the default ones too.
- `send_message()` writes to the socket directly, so call it from the `Mumble` thread only.
- `stop()` only sets the `stopping` event. The `Mumble` thread closes `control_socket` itself; do not close or replace it from another thread.
- A rejected login raises `ConnectionRejectedError` in the `Mumble` thread and ends it, unless `reconnect=True` and the type is not in `PERMANENT_REJECTS`.
- The thread also ends when `parent_thread`, the thread that created the `Mumble` object, ends.
- `init_connection()` replaces `users`, `channels`, `sound_output` and the command queue on every connection.

### Audio

- Audio goes over UDP while the server answers the pings of `UdpAudio`, otherwise through the TCP tunnel. `Mumble.udp` is `None` without `set_receive_sound(True)` or with `udp=False`.
- The server sends a client audio over UDP once one UDP ping arrived, even if its answers get lost. Any `UDPTunnel` message makes it use TCP again, until the client sends audio over UDP.
- No UDP error may leave `udp.py`: an `OSError` in `loop()` counts as a lost connection.
- `soundqueue.py` and `soundoutput.py` import `opuslib_next` as `opuslib`, which loads `libopus` on import. The whole package needs it, but no audio device.
- `sound_output` is `None` unless `set_receive_sound(True)` was called before `start()`, even for a bot that only sends.
- Incoming audio is stored in `User.sound` until it is read, unless a `SOUNDRECEIVED` callback is set. A bot that only sends sets an empty one.
- The server silently drops audio packets over 1024 bytes. `PYMUMBLE_MAX_AUDIO_FRAME_SIZE` keeps them smaller, whatever the bandwidth and packet duration.
- Outgoing audio can be stereo; incoming audio is always decoded to mono.
- `soundqueue.py` also passes `PYMUMBLE_READ_BUFFER_SIZE` to the Opus decoder as the maximum frame size. Do not change it to tune socket reads.
- Mumble 1.5 has a protobuf format for audio packets and UDP pings, over UDP and TCP. It is used only if the client and the server both announce 1.5 or newer: `Mumble.protobuf_audio` tells whether the server does. The packets do not tell which format they have.

### Protocol

- The server sends comments, images and descriptions under 128 bytes directly, and announces longer ones by hash only. `RequestBlob` takes session or channel IDs, not hashes, and the reply does not repeat the hash.
- Long comments and descriptions are requested automatically. Images are left to `User.request_texture()`, because fetching all of them on join delays audio.
- A full TLS socket raises `ssl.SSLWantWriteError`, which is not a `BlockingIOError`. `send_all()` then waits up to `PYMUMBLE_SEND_TIMEOUT` seconds.
- `select()` does not see data OpenSSL has already decrypted. `read_control_messages()` reads `pending()` bytes for that reason.
- `UserState` messages for an unknown session without a name are ignored: they are late replies about a user who left.
