# -*- coding: utf-8 -*-
from _thread import LockType
from collections import deque
from threading import Lock
from typing import Optional

from pymumble_py3.messages import Cmd


class Commands:
    """
    Store to commands to be sent to the murmur server,
    from whatever tread.
    Each command has it's own lock semaphore to signal is received an answer
    """

    def __init__(self) -> None:
        self.id = 0

        self.queue: deque[Cmd] = deque()

        self.lock = Lock()

    def new_cmd(self, cmd: Cmd) -> LockType:
        """Add a command to the queue"""
        self.lock.acquire()

        self.id += 1
        cmd.cmd_id = self.id
        self.queue.appendleft(cmd)
        cmd.lock.acquire()

        self.lock.release()
        return cmd.lock

    def is_cmd(self) -> bool:
        """Check if there is a command waiting in the queue"""
        if len(self.queue) > 0:
            return True
        else:
            return False

    def pop_cmd(self) -> Optional[Cmd]:
        """Return the next command and remove it from the queue"""
        self.lock.acquire()

        if len(self.queue) > 0:
            question = self.queue.pop()
            self.lock.release()
            return question
        else:
            self.lock.release()
            return None

    def answer(self, cmd: Cmd) -> None:
        """Unlock the command to signal it's completion"""
        cmd.lock.release()

    def discard(self, cmd: Cmd) -> None:
        """Remove a command that was not answered in time, if still queued"""
        self.lock.acquire()
        try:
            self.queue.remove(cmd)
        except ValueError:
            pass
        finally:
            self.lock.release()
