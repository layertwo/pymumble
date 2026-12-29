# Important Announcement
Hello everyone,
I don't know what to do with this project.

First, let's look at the problems and possible solutions:
1. I don't use mumble anymore, working on a bot you don't use leads to a lack of testing and motivation.
2. I don't code like I used to, my hobbies have changed, I maintain stuff I still use, but no real coding anymore.
3. pymumble isn't asynchronous. Many workarounds/patches were used to avoid freezing. Even now the latency increase with connexion time because of this.

Even if the asyncio needs a complete rewrite, I'm looking for maintainers.

Mumble teams is working on a mumble librairy, I hope it will replace this projet.
Until that time, I don't archive this project.

It was really fun, thank you all for your support!

See you in space, cowboy.

-- Azlux

-----

# PYMUMBLE python library

## Description
This library acts as a mumble client, connecting to a murmur server, exchanging states and audio.

[![Build Status](https://github.com/layertwo/pymumble/actions/workflows/ci.yml/badge.svg)](https://github.com/layertwo/pymumble/actions/workflows/ci.yml)

The API explanation is in [API.md](./API.md).

## Installing/Getting started

### Requirements

Python 3.10 or newer; CI covers 3.10 through 3.15.

**`libopus` is a mandatory OS library when sending and receiving audio**. Please refer to your package manager to install it.

### From source

- [uv](https://docs.astral.sh/uv/) installed
- `uv sync`
- You need to `import pymumble.pymumble_py3 as pymumble` into your code.
- It's will be the same if you use a git sub-module

## Development

Dependencies are managed with [uv](https://docs.astral.sh/uv/) and locked in `uv.lock`.

- `uv sync` — install dependencies into `.venv`
- `uv run pytest tests` — run the test suite
- `uv build` — build the sdist and wheel into `dist/`

## CHANGELOG

The changelog is available on the release note.

## Applications list using `pymumble`

For client application examples, you can check this list :
- [Botamusique](https://github.com/azlux/botamusique)
- [MumbleRadioPlayer](https://github.com/azlux/MumbleRadioPlayer) (archived)
- [Abot](https://github.com/ranomier/pymumble-abot)
- [MumbleRecbot](https://github.com/Robert904/mumblerecbot) (deprecated)

## Features

### Currently implemented:
- Compatible with Mumble 1.3 and 1.4 (advertises protocol 1.4.287)
- Support OPUS. Speex is not supported
- Receive and send audio, get users and channels status
- Set properties for users (mute, comments, etc.) and go to a specific channel
- Kick and ban users
- Callback mechanism to react on server events
- Manage the blobs (images, long comments, etc.)
- Can send text messages to user and channel
- Ping statistics
- Audio targets (whisper, etc.)
- Read ACL groups

### What is missing:

>  I don't need these features, so if you want one, open an issue and I will work on it.

- UDP media. Currently it works only in TCP tunneling mode (the standard fallback of Mumble when UDP is not working)
- Some server management features (user creation, editing ACLs, etc.)
- Positioning is not managed, but it should be easy to add
- Probably a lot of other small features

## Architecture

The library is based on the Mumble object, which a thread. When started, it will try
to connect to the server and start exchanging the connection messages.
This thread implements a loop which takes care of the pings, sends commands to the server,
checks for incoming messages including audio, and checks for audio to be sent out.
The rate of this loop is controlled by how long it will wait for an incoming message before continuing.

You can check if the thread is alive with `mumble_object.is_alive()`.
The Mumble thread will stop if it disconnects from the server.
This can be useful if you need to restart the thread when using a supervisor.


## Thanks

- [@raylu](https://github.com/raylu) for making `pymumble` speak into channels
- [@schlarpc](https://github.com/schlarpc) for fixes on buffer
- [@Robert904](https://github.com/Robert904) for the inital pymumble implementation
