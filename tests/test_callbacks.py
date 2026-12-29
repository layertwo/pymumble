import threading

import pytest

from pymumble_py3.callbacks import CallBacks
from pymumble_py3.constants import PYMUMBLE_CLBK_CONNECTED, PYMUMBLE_CLBK_TEXTMESSAGERECEIVED
from pymumble_py3.errors import UnknownCallbackError


def test_get_callbacks_list() -> None:
    callbacks = CallBacks()
    assert PYMUMBLE_CLBK_CONNECTED in callbacks.get_callbacks_list()
    assert len(callbacks.get_callbacks_list()) == 13


def test_set_and_get_callback() -> None:
    callbacks = CallBacks()

    def dest() -> None:
        pass

    callbacks.set_callback(PYMUMBLE_CLBK_CONNECTED, dest)
    assert callbacks.get_callback(PYMUMBLE_CLBK_CONNECTED) == [dest]


def test_add_callback() -> None:
    callbacks = CallBacks()
    callbacks.add_callback(PYMUMBLE_CLBK_CONNECTED, print)
    callbacks.add_callback(PYMUMBLE_CLBK_CONNECTED, len)
    assert callbacks.get_callback(PYMUMBLE_CLBK_CONNECTED) == [print, len]


def test_remove_callback() -> None:
    callbacks = CallBacks()
    callbacks.add_callback(PYMUMBLE_CLBK_CONNECTED, print)
    callbacks.add_callback(PYMUMBLE_CLBK_CONNECTED, len)
    callbacks.remove_callback(PYMUMBLE_CLBK_CONNECTED, print)
    assert callbacks.get_callback(PYMUMBLE_CLBK_CONNECTED) == [len]
    callbacks.remove_callback(PYMUMBLE_CLBK_CONNECTED, len)
    assert callbacks.get_callback(PYMUMBLE_CLBK_CONNECTED) is None


def test_reset_callback() -> None:
    callbacks = CallBacks()
    callbacks.set_callback(PYMUMBLE_CLBK_CONNECTED, print)
    callbacks.reset_callback(PYMUMBLE_CLBK_CONNECTED)
    assert callbacks.get_callback(PYMUMBLE_CLBK_CONNECTED) is None


def test_remove_unknown_function() -> None:
    callbacks = CallBacks()
    with pytest.raises(UnknownCallbackError):
        callbacks.remove_callback(PYMUMBLE_CLBK_CONNECTED, print)


def test_unknown_callback() -> None:
    callbacks = CallBacks()
    for method in (
        lambda: callbacks.set_callback("nope", print),
        lambda: callbacks.add_callback("nope", print),
        lambda: callbacks.get_callback("nope"),
        lambda: callbacks.remove_callback("nope", print),
        lambda: callbacks.reset_callback("nope"),
        lambda: callbacks.call_callback("nope"),
    ):
        with pytest.raises(UnknownCallbackError):
            method()


def test_call_callback_directly() -> None:
    callbacks = CallBacks()
    received: list[str] = []
    callbacks.set_callback(PYMUMBLE_CLBK_CONNECTED, received.append)
    callbacks.call_callback(PYMUMBLE_CLBK_CONNECTED, "payload")
    assert received == ["payload"]


def test_call_callback_runs_in_the_calling_thread() -> None:
    callbacks = CallBacks()
    seen = []
    callbacks.set_callback(
        PYMUMBLE_CLBK_TEXTMESSAGERECEIVED,
        lambda message: seen.append((message, threading.current_thread())),
    )
    callbacks.call_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, "payload")
    assert seen == [("payload", threading.current_thread())]


def test_call_callback_without_function() -> None:
    callbacks = CallBacks()
    callbacks.call_callback(PYMUMBLE_CLBK_CONNECTED, "payload")


def test_call_callback_exception_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    callbacks = CallBacks()
    received: list[str] = []

    def fail(message: str) -> None:
        raise OSError("broken")

    callbacks.add_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, fail)
    callbacks.add_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, received.append)
    callbacks.call_callback(PYMUMBLE_CLBK_TEXTMESSAGERECEIVED, "payload")
    assert received == ["payload"]
    assert "broken" in caplog.text
