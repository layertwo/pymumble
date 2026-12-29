# -*- coding: utf-8 -*-
import struct
from typing import TYPE_CHECKING, Union

from pymumble_py3.constants import MessageType
from pymumble_py3.mumble_pb2 import RequestBlob

if TYPE_CHECKING:
    from pymumble_py3.mumble import Mumble


class Blobs(dict[bytes, Union[str, bytes]]):  # comment/description or texture
    """
    Manage the Blob library
    """

    def __init__(self, mumble_object: "Mumble") -> None:
        self.mumble_object = mumble_object

    def get_user_comment(self, hash: bytes) -> None:
        """Request the comment of a user"""
        if hash in self:
            return
        request = RequestBlob()
        request.session_comment.extend(struct.unpack("!5I", hash))

        self.mumble_object.send_message(MessageType.REQUESTBLOB, request)

    def get_user_texture(self, hash: bytes) -> None:
        """Request the image of a user"""
        if hash in self:
            return

        request = RequestBlob()
        request.session_texture.extend(struct.unpack("!5I", hash))

        self.mumble_object.send_message(MessageType.REQUESTBLOB, request)

    def get_channel_description(self, hash: bytes) -> None:
        """Request the description/comment of a channel"""
        if hash in self:
            return

        request = RequestBlob()
        request.channel_description.extend(struct.unpack("!5I", hash))

        self.mumble_object.send_message(MessageType.REQUESTBLOB, request)
