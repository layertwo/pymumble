from pymumble_py3.commands import Commands
from pymumble_py3.messages import MoveCmd


def test_new_and_pop_cmd() -> None:
    commands = Commands()
    cmd = MoveCmd(1, 2)
    lock = commands.new_cmd(cmd)
    assert cmd.cmd_id == 1
    assert commands.is_cmd()
    assert commands.pop_cmd() is cmd
    assert not commands.is_cmd()
    assert commands.pop_cmd() is None
    commands.answer(cmd)
    assert lock.acquire(False)
    lock.release()


def test_answer_releases_lock() -> None:
    commands = Commands()
    cmd = MoveCmd(1, 2)
    lock = commands.new_cmd(cmd)
    commands.answer(cmd)
    assert lock.acquire(False)
    lock.release()
