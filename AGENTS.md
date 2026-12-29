# AGENTS.md

Guidance for coding agents working in this repository.

## Layout

- `pymumble_py3/` — the library. `mumble.py` holds the `Mumble` thread, `messages.py` the `Cmd` that queues a protobuf message for that thread, `crypto.py` the OCB2 crypt state, `soundqueue.py`/`soundoutput.py` the audio path.
- `proto/mumble.proto` — unmodified copy of `src/Mumble.proto` from [mumble-voip/mumble](https://github.com/mumble-voip/mumble).
- `pymumble_py3/mumble_pb2.py`, `mumble_pb2.pyi` — generated from it by protoc; do not edit by hand. Use the protoc release that matches the `protobuf` pin (protoc 37.1 for protobuf 7.37.1).
- `tests/` — pytest, no external server required.
- `examples/` — runnable bots; not part of the package.

## Commands

```sh
uv sync                # create .venv and install deps + dev group
uv run pytest tests    # test suite
uv build               # sdist + wheel into dist/

# regenerate mumble_pb2.py and mumble_pb2.pyi
protoc -I proto --python_out=pymumble_py3 --pyi_out=pymumble_py3 mumble.proto
perl -ni -e 'print unless /^\s*None: /' pymumble_py3/mumble_pb2.pyi  # Reject.RejectType.None is not valid Python
uv run black pymumble_py3 && uv run isort pymumble_py3
```

Dependencies live in `pyproject.toml` and are locked in `uv.lock`. Use `uv add` / `uv remove` so the lock stays in sync, and commit the lock. There is no `setup.py` or `requirements.txt`.

Coverage is on by default (`--cov=pymumble_py3` in `[tool.pytest.ini_options]`), so `uv run pytest tests` writes `.coverage`. CI turns that into a PR comment via `python-coverage-comment-action`; there is no Codecov.

## Releasing

The version comes from `PYMUMBLE_VERSION` in `pymumble_py3/constants.py`, which `pyproject.toml` reads dynamically. Bump it there.

## Conventions

- Conventional Commits, one commit per PR; follow-up fixes are amended and pushed with `--force-with-lease`.
- Keep comments to two lines. Say why, not what.
- `mumble_pb2.py` and `mumble_pb2.pyi` are the only generated files; keep formatting elsewhere as PEP 8 with 4-space indent.
- Mumble TLS uses `_wrap_socket()` with a TLSv1.2 minimum and `ssl.CERT_NONE` by default (`mumble.py`). Do not reintroduce `ssl.wrap_socket()`; it no longer exists.

## Things that bite

- `Mumble` is a `threading.Thread`; `is_ready()` blocks until connected and returns `None`, so never treat it as a boolean predicate.
- Audio runs over TCP tunnel only, and needs `libopus` present on the OS.
- `soundqueue.py` and `soundoutput.py` import `opuslib_next` as `opuslib`, so the native lib is needed even for headless encode/decode tests. No audio device is required for those; playback is the caller's problem.
