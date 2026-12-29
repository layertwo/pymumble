"""Runs pymumble against the real Mumble servers of the integration job in ci.yml"""

import array
import math
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import pymumble_py3.mumble
from pymumble_py3 import Mumble
from pymumble_py3.callbacks import CallBacks
from pymumble_py3.channels import Channel
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_ACLRECEIVED,
    PYMUMBLE_CLBK_PERMISSIONDENIED,
    PYMUMBLE_CLBK_SOUNDRECEIVED,
    PYMUMBLE_CLBK_TEXTMESSAGERECEIVED,
    PYMUMBLE_CLBK_USERCREATED,
    PYMUMBLE_CLBK_USERREMOVED,
    PYMUMBLE_CLBK_USERUPDATED,
    ConnectionState,
    MessageType,
)
from pymumble_py3.errors import ACLChanGroupNotExist, TextTooLongError
from pymumble_py3.messages import Cmd
from pymumble_py3.mumble_pb2 import ACL, Authenticate
from pymumble_py3.soundoutput import SoundOutput
from pymumble_py3.users import User

pymumble_py3.mumble.PYMUMBLE_CONNECTION_RETRY_INTERVAL = 1

ROOT = Path(__file__).parent.parent
MAIN_PORT = 64738  # the examples use the default port
SMALL_PORT = 64739
LONG_TEXT = "é漢😀 comment " * 150
IMAGE_DATA = bytes(range(256)) * 450

ends_a_client = pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")


def until(condition: Callable[[], object], timeout: float = 15) -> None:
    """Wait for a condition, which may look up users or channels that are not known yet"""
    deadline = time.monotonic() + timeout
    while True:
        try:
            if condition():
                return
        except LookupError:
            pass
        assert time.monotonic() < deadline, "the condition is still false"
        time.sleep(0.01)


class Client(Mumble):
    """Records the events and the audio it receives"""

    def __init__(self, name: str, port: int = MAIN_PORT, **kwargs: Any) -> None:
        super().__init__("127.0.0.1", name, port=port, **kwargs)
        self.daemon = True
        self.events: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
        self.heard: dict[str, bytes] = defaultdict(bytes)
        for event in CallBacks():
            self.callbacks.add_callback(event, lambda *args, e=event: self.events[e].append(args))
        self.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, self.hear)
        self.set_receive_sound(True)

    def hear(self, user: User, chunk: Any) -> None:
        self.heard[user["name"]] += chunk.pcm

    @property
    def is_connected(self) -> bool:
        return self.connected == ConnectionState.CONNECTED

    @property
    def me(self) -> User:
        assert self.users.myself is not None
        return self.users.myself

    @property
    def output(self) -> SoundOutput:
        assert self.sound_output is not None
        return self.sound_output

    def find_user(self, name: str) -> User:
        for user in list(self.users.values()):
            if user.get("name") == name:
                return user
        raise KeyError(name)

    def find_channel(self, name: str) -> Channel:
        for channel in list(self.channels.values()):
            if channel.get("name") == name:
                return channel
        raise KeyError(name)

    def links(self, name: str) -> list[str]:
        return sorted(self.channels[id]["name"] for id in self.find_channel(name).get("links", []))


Connect = Callable[..., Client]


def tone(seconds: float = 1, channels: int = 1) -> bytes:
    samples = array.array("h")
    for i in range(int(48000 * seconds)):
        samples.extend([int(9000 * math.sin(2 * math.pi * 440 * i / 48000))] * channels)
    return samples.tobytes()


def assert_hears_tone(listener: Client, speaker: str, seconds: float = 1) -> int:
    """The audio must have the right length and pitch, return its loudness"""
    size = int(48000 * 2 * seconds)
    until(lambda: len(listener.heard[speaker]) >= size * 0.95)
    samples = array.array("h", listener.heard.pop(speaker))
    middle = samples[len(samples) // 4 : len(samples) * 3 // 4]
    periods = sum(1 for a, b in zip(middle, middle[1:]) if a < 0 <= b)
    assert periods / (len(middle) / 48000) == pytest.approx(440, abs=5)
    return max(middle)


def restart_main() -> None:
    subprocess.run(["docker", "restart", os.environ["MUMBLE_CONTAINER"]], check=True)


@pytest.fixture(scope="session", autouse=True)
def servers() -> None:
    restart_main()  # Mumble 1.6 ignores the admin password on the first start
    for client in (
        Client("SuperUser", password="admin", reconnect=True),
        Client("ready", port=SMALL_PORT, password="secret", reconnect=True),
    ):
        client.start()
        until(lambda: client.is_connected, 60)
        client.stop()
        client.join()


@pytest.fixture
def connect() -> Iterator[Connect]:
    clients: list[Client] = []

    def connect(name: str, start: bool = True, **kwargs: Any) -> Client:
        client = Client(name, **kwargs)
        clients.append(client)
        if start:
            client.start()
            client.is_ready()
            assert client.is_connected
        return client

    yield connect
    for client in clients:
        if client.is_alive():
            client.stop()
            client.join(15)
            assert not client.is_alive()


@pytest.fixture
def alice(connect: Connect) -> Client:
    return connect("alice")


@pytest.fixture
def bob(connect: Connect, alice: Client) -> Client:
    bob = connect("bob")
    until(lambda: alice.find_user("bob") and bob.find_user("alice"))
    return bob


@pytest.fixture
def admin(connect: Connect) -> Client:
    return connect("SuperUser", password="admin")


@pytest.fixture
def certificate(tmp_path: Path) -> dict[str, str]:
    files = {"certfile": str(tmp_path / "cert.pem"), "keyfile": str(tmp_path / "key.pem")}
    command = "openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=pymumble".split()
    command += ["-out", files["certfile"], "-keyout", files["keyfile"]]
    subprocess.run(command, check=True, capture_output=True)
    return files


@ends_a_client
def test_wrong_password_is_not_retried(connect: Connect) -> None:
    client = connect("eve", start=False, port=SMALL_PORT, password="wrong", reconnect=True)
    client.start()
    until(lambda: not client.is_alive())
    assert not client.is_connected


def test_full_server_is_retried(connect: Connect) -> None:
    first = connect("first", port=SMALL_PORT, password="secret", reconnect=True)
    second = connect("second", start=False, port=SMALL_PORT, password="secret", reconnect=True)
    second.start()
    second.is_ready()
    assert not second.is_connected
    first.stop()
    until(lambda: second.is_connected)


@ends_a_client
def test_certificate_is_checked_on_request(connect: Connect) -> None:
    client = connect("careful", start=False, verify_mode=ssl.CERT_REQUIRED)
    client.start()
    client.is_ready()
    assert not client.is_connected  # the certificate of the server is self-signed


def test_text_messages(connect: Connect, alice: Client, bob: Client) -> None:
    carol = connect("carol")

    def texts(client: Client) -> list[str]:
        return [args[0].message for args in client.events[PYMUMBLE_CLBK_TEXTMESSAGERECEIVED]]

    alice.find_user("bob").send_text_message("private é漢😀")
    alice.my_channel().send_text_message("public")
    until(lambda: texts(bob) == ["private é漢😀", "public"])
    until(lambda: texts(carol) == ["public"])
    with pytest.raises(TextTooLongError):
        alice.find_user("bob").send_text_message("x" * 6000)


def test_comment(connect: Connect, alice: Client, bob: Client) -> None:
    for comment in ("short", LONG_TEXT):  # the server only announces the long one
        alice.me.comment(comment)
        until(lambda: bob.find_user("alice")["comment"] == comment)
        updates = [changes for _, changes in bob.events[PYMUMBLE_CLBK_USERUPDATED]]
        until(lambda: any(changes.get("comment") == comment for changes in updates))
    late = connect("late")
    until(lambda: late.find_user("alice")["comment"] == LONG_TEXT)
    alice.me.comment("")
    until(lambda: bob.find_user("alice")["comment"] == "")


def test_image(connect: Connect, alice: Client, bob: Client) -> None:
    alice.me.texture(b"small")
    until(lambda: bob.find_user("alice")["texture"] == b"small")
    alice.me.texture(IMAGE_DATA)
    until(lambda: bob.find_user("alice")["texture_hash"])
    assert bob.find_user("alice").get_property("texture") is None
    bob.find_user("alice").request_texture()
    until(lambda: bob.find_user("alice")["texture"] == IMAGE_DATA)

    # a command sent by a callback during the login must not block it
    late = connect("late", start=False)
    late.callbacks.add_callback(
        PYMUMBLE_CLBK_USERCREATED,
        lambda user: user.request_texture() if "texture_hash" in user else None,
    )
    late.start()
    until(lambda: late.find_user("alice")["texture"] == IMAGE_DATA)


@pytest.mark.parametrize("packet", [0.02, 0.06])
def test_audio(alice: Client, bob: Client, packet: float) -> None:
    alice.output.set_audio_per_packet(packet)
    alice.output.add_sound(tone(1.2))
    assert_hears_tone(bob, "alice", 1.2)


def test_audio_stereo(connect: Connect, bob: Client) -> None:
    connect("stereo", stereo=True).output.add_sound(tone(channels=2))
    assert_hears_tone(bob, "stereo")


def test_audio_with_position(alice: Client, bob: Client) -> None:
    for client in (alice, bob):
        client.me.update_context(b"game")  # the server only sends the position within a context
    alice.positional = (1.1, -250.7, 33.3)
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")


def test_audio_with_low_bandwidth(connect: Connect, bob: Client) -> None:
    speaker = connect("thrifty", start=False)
    speaker.set_bandwidth(30000)
    speaker.start()
    speaker.is_ready()
    assert speaker.bandwidth == 30000
    speaker.output.add_sound(tone())
    assert_hears_tone(bob, "thrifty")


def test_opus_turned_off_by_the_server(connect: Connect, alice: Client, bob: Client) -> None:
    old = connect("old", start=False)
    send_message = old.send_message

    def send_without_opus(type: int, message: Any) -> None:
        if isinstance(message, Authenticate):
            message.opus = False
            message.celt_versions.append(-2147483637)  # CELT 0.7.0
        send_message(type, message)

    old.send_message = send_without_opus  # type: ignore[method-assign]
    old.start()
    until(lambda: alice.output.encoder is None and bob.output.encoder is None)
    alice.output.add_sound(tone())
    alice.find_user("bob").send_text_message("still here")
    until(lambda: bob.events[PYMUMBLE_CLBK_TEXTMESSAGERECEIVED])
    assert not bob.heard["alice"]

    old.stop()
    assert_hears_tone(bob, "alice")


def test_audio_format_of_the_server(alice: Client) -> None:
    version = os.environ.get("MUMBLE_VERSION")
    if not version:
        pytest.skip("needs MUMBLE_VERSION")
    assert alice.protobuf_audio is not version.startswith("v1.4.")


def test_audio_over_udp(alice: Client, bob: Client) -> None:
    until(lambda: alice.udp_active and bob.udp_active)
    assert bob.udp is not None
    received = bob.udp.crypt.uiGood
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")
    assert bob.udp.crypt.uiGood >= received + 45  # 50 packets a second


def test_audio_over_tcp_only(connect: Connect, bob: Client) -> None:
    speaker = connect("tunnel", udp=False)
    speaker.output.add_sound(tone())
    assert_hears_tone(bob, "tunnel")
    until(lambda: bob.udp_active)
    bob.output.add_sound(tone())
    assert_hears_tone(speaker, "bob")
    assert not speaker.udp_active


def test_audio_when_udp_stops_working(alice: Client, bob: Client) -> None:
    """Both ways, for a client that only listens too: the server has to be told"""
    until(lambda: alice.udp_active and bob.udp_active)
    assert bob.udp is not None
    working = bob.udp.socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as silent:
        silent.bind(("127.0.0.1", 0))
        blocked = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        blocked.setblocking(False)
        blocked.connect(silent.getsockname())
        bob.udp.socket = blocked
        until(lambda: not bob.udp_active)
        alice.output.add_sound(tone())
        assert_hears_tone(bob, "alice")
        bob.output.add_sound(tone())
        assert_hears_tone(alice, "bob")

        bob.udp.socket = working
        until(lambda: bob.udp_active)
        blocked.close()
    bob.output.add_sound(tone())
    assert_hears_tone(alice, "bob")
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")


def test_udp_recovers_after_losing_sync(alice: Client, bob: Client) -> None:
    until(lambda: alice.udp_active and bob.udp_active)
    assert bob.udp is not None
    bob.udp.crypt.encrypt_iv = os.urandom(16)
    bob.udp.crypt.decrypt_iv = os.urandom(16)
    until(lambda: not bob.udp_active)
    until(lambda: bob.udp_active, 30)
    bob.output.add_sound(tone())
    assert_hears_tone(alice, "bob")
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")


def test_whisper(connect: Connect, alice: Client, bob: Client) -> None:
    carol = connect("carol")
    alice.output.set_whisper(alice.find_user("bob")["session"])
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")
    assert not carol.heard["alice"]

    alice.output.remove_whisper()
    alice.output.add_sound(tone())
    assert_hears_tone(carol, "alice")


def test_audio_and_channels(admin: Client, alice: Client, bob: Client) -> None:
    admin.channels.new_channel(0, "studio")
    until(lambda: alice.find_channel("studio") and bob.find_channel("studio"))
    alice.find_channel("studio").move_in()
    until(lambda: bob.find_user("alice")["channel_id"] == bob.find_channel("studio").get_id())
    until(lambda: alice.my_channel()["name"] == "studio")
    assert [user["name"] for user in bob.find_channel("studio").get_users()] == ["alice"]

    alice.output.set_whisper(0, channel=True)
    alice.output.add_sound(tone())
    assert_hears_tone(bob, "alice")
    alice.output.remove_whisper()

    # admin joins to know when the audio has been sent, bob stays outside
    admin.find_channel("studio").move_in()
    until(lambda: admin.my_channel()["name"] == "studio")
    bob.heard.clear()
    alice.output.add_sound(tone())
    assert_hears_tone(admin, "alice")
    assert not bob.heard["alice"]

    bob.me.add_listening_channels([bob.find_channel("studio").get_id()])
    until(lambda: alice.find_user("bob").get("listening_channel_add"))
    alice.output.add_sound(tone())
    full = assert_hears_tone(bob, "alice")

    if bob.protobuf_audio:  # Mumble 1.4 does not know this volume
        bob.me.set_listening_volume(bob.find_channel("studio").get_id(), 0.25)
        until(lambda: bob.me.get("listening_volume_adjustment"))
        alice.output.add_sound(tone())
        assert assert_hears_tone(bob, "alice") == pytest.approx(full * 0.25, rel=0.1)
    admin.find_channel("studio").remove()
    until(lambda: alice.my_channel().get_id() == 0)


def test_channel_properties(connect: Connect, admin: Client, bob: Client) -> None:
    admin.channels.new_channel(0, "draft")
    until(lambda: admin.find_channel("draft"))
    channel = admin.find_channel("draft")
    channel.set_channel_description(LONG_TEXT)
    channel.set_channel_max_users(7)
    channel.rename_channel("final")
    until(lambda: bob.find_channel("final")["max_users"] == 7)
    until(lambda: bob.find_channel("final")["description"] == LONG_TEXT)
    late = connect("late")
    until(lambda: late.find_channel("final")["description"] == LONG_TEXT)
    channel.remove()
    until(lambda: channel.get_id() not in bob.channels)


def test_channel_links(connect: Connect, admin: Client, bob: Client) -> None:
    for name in "ABC":
        admin.channels.new_channel(0, name)
        until(lambda: admin.find_channel(name) and bob.find_channel(name))
    a, b, c = (admin.find_channel(name) for name in "ABC")
    a.link(b.get_id())
    a.link(c.get_id())
    late = connect("late")
    for client in (admin, bob, late):
        until(lambda: client.links("A") == ["B", "C"])
        until(lambda: client.links("B") == client.links("C") == ["A"])

    b.remove()
    until(lambda: admin.links("A") == bob.links("A") == ["C"])
    a.unlink_all()
    until(lambda: bob.links("A") == bob.links("C") == [])
    assert connect("later").links("A") == []  # the server agrees
    a.remove()
    c.remove()


def test_permission_denied(alice: Client) -> None:
    alice.channels.new_channel(0, "forbidden")
    until(lambda: alice.events[PYMUMBLE_CLBK_PERMISSIONDENIED])
    denied = alice.events[PYMUMBLE_CLBK_PERMISSIONDENIED][0][0]
    assert alice.denial_type(denied.type) == "Permission"


def test_user_states(admin: Client, alice: Client, bob: Client) -> None:
    until(lambda: admin.find_user("bob"))
    admin.find_user("bob").mute()
    until(lambda: alice.find_user("bob")["mute"])
    admin.find_user("bob").unmute()
    until(lambda: not alice.find_user("bob")["mute"])
    bob.me.deafen()
    until(lambda: alice.find_user("bob")["self_deaf"])
    bob.me.recording()
    until(lambda: alice.find_user("bob")["recording"])


def test_move_user(admin: Client, alice: Client) -> None:
    admin.channels.new_channel(0, "lounge")
    until(lambda: admin.find_channel("lounge") and admin.find_user("alice"))
    lounge = admin.find_channel("lounge").get_id()
    admin.find_user("alice").move_in(lounge)
    until(lambda: alice.my_channel().get_id() == lounge)
    assert admin.my_channel().get_id() == 0
    alice.me.move_in(0)
    until(lambda: admin.find_user("alice")["channel_id"] == 0)
    admin.find_channel("lounge").remove()


def test_kick_and_reconnect(connect: Connect, admin: Client, alice: Client) -> None:
    target = connect("target", reconnect=True)
    target.set_bandwidth(40000)
    target.callbacks.add_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, lambda message: 1 / 0)
    until(lambda: alice.find_user("target") and admin.find_user("target"))
    alice.find_user("target").send_text_message("this callback fails")
    until(lambda: target.events[PYMUMBLE_CLBK_TEXTMESSAGERECEIVED])

    session = target.users.myself_session
    admin.find_user("target").kick("bye")
    until(lambda: alice.events[PYMUMBLE_CLBK_USERREMOVED])
    assert alice.events[PYMUMBLE_CLBK_USERREMOVED][0][1].reason == "bye"
    until(lambda: target.is_connected and target.users.myself_session not in (0, session))
    assert target.bandwidth == 40000
    alice.output.add_sound(tone())
    assert_hears_tone(target, "alice")


def test_change_acl_groups(admin: Client) -> None:
    admin.channels.new_channel(0, "club")
    until(lambda: admin.find_channel("club"))
    club = admin.find_channel("club")

    def replace(groups: list[Any], rules: list[Any]) -> None:
        """Like another admin: the bot does not get to know the change"""
        message = ACL(channel_id=club.get_id(), groups=groups, acls=rules)
        admin.execute_command(Cmd(MessageType.ACL, message))

    def received() -> ACL:
        events = admin.events[PYMUMBLE_CLBK_ACLRECEIVED]
        events.clear()
        club.request_acl()
        until(lambda: events)
        return events[-1][0]  # type: ignore[no-any-return]

    rules = [
        ACL.ChanACL(group="all", inherited=False, apply_subs=False, grant=0, deny=4),
        ACL.ChanACL(group="all", inherited=False, apply_here=False, grant=8, deny=0),
    ]
    replace([{"name": "dj"}, {"name": "old"}], rules)
    club.acl.add_user("dj", 0)
    acl = received()
    assert [(r.apply_here, r.grant, r.deny) for r in acl.acls if not r.inherited] == [
        (True, 0, 4),
        (False, 8, 0),
    ]
    assert list(club.acl.groups["dj"].add) == [0]

    replace([{"name": "dj"}], [])
    club.acl.add_remove_user("dj", 0)
    acl = received()
    assert [rule for rule in acl.acls if not rule.inherited] == []
    assert "old" not in club.acl.groups
    assert (club.acl.groups["dj"].add, club.acl.groups["dj"].remove) == ([], [0])

    with pytest.raises(ACLChanGroupNotExist):
        club.acl.add_user("unknown", 0)

    replace([{"name": "dj"}], [])
    admin.callbacks.add_callback(
        PYMUMBLE_CLBK_USERUPDATED, lambda user, changes: club.acl.add_user("dj", 0)
    )
    admin.me.recording()
    until(lambda: club.acl.groups["dj"].add == [0])
    assert [group.add for group in received().groups if group.name == "dj"] == [[0]]
    club.remove()


def test_change_acl_groups_without_permission(alice: Client) -> None:
    start = time.monotonic()
    with pytest.raises(ACLChanGroupNotExist):
        alice.channels[0].acl.add_user("admin", 1)
    assert time.monotonic() - start < 2


def test_registered_user_and_restart(
    connect: Connect, admin: Client, bob: Client, certificate: dict[str, str]
) -> None:
    name = f"member{time.time_ns()}"  # the server keeps registered names
    member = connect(name, reconnect=True, **certificate)
    member.me.register()
    until(lambda: admin.find_user(name)["user_id"] > 0)
    member.me.texture(IMAGE_DATA)
    until(lambda: bob.find_user(name)["texture_hash"])

    user_id = admin.find_user(name)["user_id"]
    acl = admin.channels[0].acl
    acl.add_user("admin", user_id)
    admin.channels[0].request_acl()
    until(lambda: admin.events[PYMUMBLE_CLBK_ACLRECEIVED])
    member.channels.new_channel(0, f"by {name}")
    until(lambda: bob.find_channel(f"by {name}"))
    acl.del_user("admin", user_id)
    member.channels.new_channel(0, "refused")
    until(lambda: member.events[PYMUMBLE_CLBK_PERMISSIONDENIED])

    listener = connect("listener", reconnect=True)
    before = listener.users, member.users
    restart_main()
    until(lambda: not bob.is_alive())  # it does not reconnect
    until(lambda: listener.is_connected and listener.users is not before[0], 60)
    until(lambda: member.is_connected and member.users is not before[1], 60)
    until(lambda: listener.find_user(name)["user_id"] == user_id)
    listener.find_user(name).request_texture()
    until(lambda: listener.find_user(name)["texture"] == IMAGE_DATA)
    until(lambda: member.find_user("listener"))
    member.output.add_sound(tone())
    assert_hears_tone(listener, name)


@pytest.fixture
def run() -> Iterator[Callable[..., subprocess.Popen[str]]]:
    processes: list[subprocess.Popen[str]] = []

    def run(*args: str) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            [sys.executable, *args], cwd=ROOT, stdin=subprocess.PIPE, text=True
        )
        processes.append(process)
        return process

    yield run
    for process in processes:
        process.kill()
        process.communicate()


Run = Callable[..., subprocess.Popen[str]]


def test_readme_example(alice: Client, run: Run) -> None:
    code = re.search(r"```python\n(.*?)```", (ROOT / "README.md").read_text("utf-8"), re.S)
    assert code
    run("-c", code[1])
    until(lambda: alice.find_user("EchoBot"))
    alice.find_user("EchoBot").send_text_message("hello")
    until(lambda: alice.events[PYMUMBLE_CLBK_TEXTMESSAGERECEIVED])
    assert alice.events[PYMUMBLE_CLBK_TEXTMESSAGERECEIVED][0][0].message == "hello"


def test_echobot(alice: Client, run: Run) -> None:
    run("examples/echobot.py")
    until(lambda: alice.find_user("Bob"))
    alice.output.add_sound(tone())
    assert_hears_tone(alice, "Bob")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_music_bot(alice: Client, run: Run, tmp_path: Path) -> None:
    music = tmp_path / "tone.wav"
    source = "sine=frequency=440:duration=2:sample_rate=44100"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-ac", "2", str(music)]
    subprocess.run(command, check=True)
    run("examples/music_bot.py", "-s", "localhost", "-n", "music", str(music))
    assert_hears_tone(alice, "music", 2)


@pytest.mark.skipif(not shutil.which("espeak"), reason="needs espeak and ffmpeg")
def test_talking_bot(connect: Connect, run: Run) -> None:
    listener = connect("listener")
    process = run("examples/talking_bot.py")
    until(lambda: listener.find_user("Alice"))
    assert process.stdin
    process.stdin.write("Hello, this is a test.\n")
    process.stdin.flush()
    until(lambda: len(listener.heard["Alice"]) > 48000 * 2)
    assert max(array.array("h", listener.heard["Alice"])) > 1000
