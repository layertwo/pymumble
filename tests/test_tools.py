from pymumble_py3.tools import tohex


def test_tohex():
    assert tohex(b"\x01\x02") == "\n0102"
