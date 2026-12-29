# -*- coding: utf-8 -*-

import logging
from typing import Callable, Optional

from pymumble_py3.constants import (
    PYMUMBLE_CLBK_ACLRECEIVED,
    PYMUMBLE_CLBK_CHANNELCREATED,
    PYMUMBLE_CLBK_CHANNELREMOVED,
    PYMUMBLE_CLBK_CHANNELUPDATED,
    PYMUMBLE_CLBK_CONNECTED,
    PYMUMBLE_CLBK_CONTEXTACTIONRECEIVED,
    PYMUMBLE_CLBK_DISCONNECTED,
    PYMUMBLE_CLBK_PERMISSIONDENIED,
    PYMUMBLE_CLBK_SOUNDRECEIVED,
    PYMUMBLE_CLBK_TEXTMESSAGERECEIVED,
    PYMUMBLE_CLBK_USERCREATED,
    PYMUMBLE_CLBK_USERREMOVED,
    PYMUMBLE_CLBK_USERUPDATED,
)
from pymumble_py3.errors import UnknownCallbackError


class CallBacks(dict[str, Optional[list[Callable[..., object]]]]):
    """
    Define the callbacks that can be registered by the application.
    Multiple functions can be assigned to a callback using "add_callback"

    The call is done from within the pymumble loop thread, it's important to
    keep processing short to avoid delays on audio transmission
    """

    def __init__(self) -> None:
        self.update(
            {
                PYMUMBLE_CLBK_CONNECTED: None,  # Connection succeeded
                PYMUMBLE_CLBK_DISCONNECTED: None,  # Connection as been dropped
                PYMUMBLE_CLBK_CHANNELCREATED: None,  # send the created channel object as parameter
                PYMUMBLE_CLBK_CHANNELUPDATED: None,  # send the updated channel object and a dict with all the modified fields as parameter
                PYMUMBLE_CLBK_CHANNELREMOVED: None,  # send the removed channel object as parameter
                PYMUMBLE_CLBK_USERCREATED: None,  # send the added user object as parameter
                PYMUMBLE_CLBK_USERUPDATED: None,  # send the updated user object and a dict with all the modified fields as parameter
                PYMUMBLE_CLBK_USERREMOVED: None,  # send the removed user object and the mumble message as parameter
                PYMUMBLE_CLBK_SOUNDRECEIVED: None,  # send the user object that received the sound and the SoundChunk object itself
                PYMUMBLE_CLBK_TEXTMESSAGERECEIVED: None,  # Send the received message
                PYMUMBLE_CLBK_CONTEXTACTIONRECEIVED: None,  # Send the contextaction message
                PYMUMBLE_CLBK_ACLRECEIVED: None,  # Send the received ACL permissions object
                PYMUMBLE_CLBK_PERMISSIONDENIED: None,  # Permission Denied for some action, send information
            }
        )

    def set_callback(self, callback: str, dest: Callable[..., object]) -> None:
        """Define the function to call for a specific callback.  Suppress any existing callback function"""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        self[callback] = [dest]

    def add_callback(self, callback: str, dest: Callable[..., object]) -> None:
        """Add the function to call for a specific callback."""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        callbacks = self[callback]
        if callbacks is None:
            callbacks = []
            self[callback] = callbacks
        callbacks.append(dest)

    def get_callback(self, callback: str) -> Optional[list[Callable[..., object]]]:
        """Get the functions assigned to a callback as a list. Return None if no callback defined"""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        return self[callback]

    def remove_callback(self, callback: str, dest: Callable[..., object]) -> None:
        """Remove a specific function from a specific callback.  Function object must be the one added before."""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        callbacks = self[callback]
        if callbacks is None or dest not in callbacks:
            raise UnknownCallbackError('Function not registered for callback "%s".' % callback)

        callbacks.remove(dest)
        if len(callbacks) == 0:
            self[callback] = None

    def reset_callback(self, callback: str) -> None:
        """remove functions for a defined callback"""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        self[callback] = None

    def call_callback(self, callback: str, *pos_parameters: object) -> None:
        """Call all the registered function for a specific callback."""
        if callback not in self:
            raise UnknownCallbackError('Callback "%s" does not exists.' % callback)

        callbacks = self[callback]
        if callbacks:
            for func in callbacks:
                try:
                    func(*pos_parameters)
                except Exception:  # an application error must not end the connection
                    logging.getLogger("PyMumble").exception("Error in callback %s", callback)

    def __call__(self, callback: str, *pos_parameters: object) -> None:
        """shortcut to be able to call the dict element as a function"""
        self.call_callback(callback, *pos_parameters)

    def get_callbacks_list(self) -> list[str]:
        """Get a list of all callbacks"""
        return list(self.keys())
