import pytest

from pymumble_py3 import errors


@pytest.mark.parametrize(
    "cls",
    [
        errors.CodecNotSupportedError,
        errors.ConnectionRejectedError,
        errors.InvalidFormatError,
        errors.UnknownCallbackError,
        errors.UnknownChannelError,
        errors.InvalidSoundDataError,
        errors.InvalidVarInt,
    ],
)
def test_repr_errors(cls: type[Exception]) -> None:
    assert str(cls("value")) == repr("value")


def test_special_errors() -> None:
    assert str(errors.TextTooLongError(10)) == "Maximum Text allowed length: 10"
    assert str(errors.ImageTooBigError(20)) == "Maximum Text/Image allowed length: 20"
    assert str(errors.ACLChanGroupNotExist("admin")) == "ACL ChanGroup does not exist: admin"
