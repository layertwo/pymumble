"""
Ported from Mumble src/tests/TestCrypt/TestCrypt.cpp

=============================================================

Copyright 2005-2020 The Mumble Developers. All rights reserved.
Use of this source code is governed by a BSD-style license
that can be found in the LICENSE file at the root of the
Mumble source tree or at <https://www.mumble.info/LICENSE>.
"""

import pytest

from pymumble_py3.crypto import (
    AES_BLOCK_SIZE,
    CryptStateOCB2,
    DecryptFailedException,
    EncryptFailedException,
    decrement_iv,
    increment_iv,
    ocb_decrypt,
    ocb_encrypt,
)


@pytest.fixture()
def rawkey() -> bytes:
    return bytes(
        (
            0x00,
            0x01,
            0x02,
            0x03,
            0x04,
            0x05,
            0x06,
            0x07,
            0x08,
            0x09,
            0x0A,
            0x0B,
            0x0C,
            0x0D,
            0x0E,
            0x0F,
        )
    )


@pytest.fixture()
def nonce() -> bytes:
    return bytes(
        (
            0xFF,
            0xEE,
            0xDD,
            0xCC,
            0xBB,
            0xAA,
            0x99,
            0x88,
            0x77,
            0x66,
            0x55,
            0x44,
            0x33,
            0x22,
            0x11,
            0x00,
        )
    )


def test_reverserecovery() -> None:
    enc = CryptStateOCB2()
    dec = CryptStateOCB2()
    enc.gen_key()

    # For our testcase, we're going to FORCE iv
    enc.encrypt_iv = bytes((0x55,) * AES_BLOCK_SIZE)
    dec.set_key(enc.raw_key, enc.decrypt_iv, enc.encrypt_iv)

    secret = "abcdefghi".encode("ascii")

    crypted = [enc.encrypt(secret) for _ in range(128)]

    i = 0
    for crypt in reversed(crypted[-30:]):
        print(i)
        i += 1
        dec.decrypt(crypt, len(secret))
    for crypt in reversed(crypted[:-30]):
        with pytest.raises(DecryptFailedException):
            dec.decrypt(crypt, len(secret))
    for crypt in reversed(crypted[-30:]):
        with pytest.raises(DecryptFailedException):
            dec.decrypt(crypt, len(secret))

    # Extensive replay attack test
    crypted = [enc.encrypt(secret) for _ in range(512)]

    for crypt in crypted:
        dec.decrypt(crypt, len(secret))
    for crypt in crypted:
        with pytest.raises(DecryptFailedException):
            dec.decrypt(crypt, len(secret))


def test_ivrecovery() -> None:
    enc = CryptStateOCB2()
    dec = CryptStateOCB2()
    enc.gen_key()

    # For our testcase, we're going to FORCE iv
    enc.encrypt_iv = bytes((0x55,) * AES_BLOCK_SIZE)
    dec.set_key(enc.raw_key, enc.decrypt_iv, enc.encrypt_iv)

    secret = "abcdefghi".encode("ascii")

    crypted = enc.encrypt(secret)

    # Can decrypt
    decr = dec.decrypt(crypted, len(secret))
    # ... correctly.
    assert secret == decr

    # But will refuse to reuse same IV.
    with pytest.raises(DecryptFailedException):
        dec.decrypt(crypted, len(secret))

    # Recover from lost packet.
    for i in range(16):
        crypted = enc.encrypt(secret)
    decr = dec.decrypt(crypted, len(secret))

    # Wraparound.
    for i in range(128):
        dec.uiLost = 0
        for j in range(15):
            crypted = enc.encrypt(secret)
        decr = dec.decrypt(crypted, len(secret))
        assert dec.uiLost == 14

    assert enc.encrypt_iv == dec.decrypt_iv

    # Wrap too far
    for i in range(257):
        crypted = enc.encrypt(secret)

    with pytest.raises(DecryptFailedException):
        dec.decrypt(crypted, len(secret))

    # Sync it
    dec.decrypt_iv = enc.encrypt_iv
    crypted = enc.encrypt(secret)

    decr = dec.decrypt(crypted, len(secret))


def test_invalid_lengths() -> None:
    cs = CryptStateOCB2()
    with pytest.raises(Exception):
        cs.raw_key = b"short"
    with pytest.raises(Exception):
        cs.encrypt_iv = b"short"
    with pytest.raises(Exception):
        cs.decrypt_iv = b"short"


@pytest.mark.parametrize("size", [1, 15, 16, 17, 60])
def test_encrypted_packet_has_no_padding(size: int) -> None:
    enc, dec = CryptStateOCB2(), CryptStateOCB2()
    dec.set_key(enc.raw_key, enc.decrypt_iv, enc.encrypt_iv)
    source = bytes(range(1, size + 1))
    packet = enc.encrypt(source)
    assert len(packet) == size + 4
    assert dec.decrypt(packet, size) == source


def test_decrypt_short_source() -> None:
    cs = CryptStateOCB2()
    with pytest.raises(DecryptFailedException):
        cs.decrypt(b"abc", 3)


def test_decrypt_late_wraparound(rawkey: bytes) -> None:
    cs = CryptStateOCB2()
    cs.set_key(rawkey, bytearray(16), bytearray([0x02, 5] + [0] * 14))
    source = b"\xff\x00\x00\x00" + bytes(16)
    with pytest.raises(DecryptFailedException):
        cs.decrypt(source, 16)


def test_decrypt_lost_wraparound(rawkey: bytes) -> None:
    cs = CryptStateOCB2()
    cs.set_key(rawkey, bytearray(16), bytearray([200] + [0] * 15))
    source = b"\x0a\x00\x00\x00" + bytes(16)
    with pytest.raises(DecryptFailedException):
        cs.decrypt(source, 16)


def test_iv_carry_across_the_whole_block() -> None:
    iv = bytearray(b"\xff" * AES_BLOCK_SIZE)
    assert increment_iv(iv) == bytearray(AES_BLOCK_SIZE)

    iv = bytearray(AES_BLOCK_SIZE)
    assert decrement_iv(iv) == bytearray(b"\xff" * AES_BLOCK_SIZE)


def test_testvectors(rawkey: bytes) -> None:
    # Test vectors are from draft-krovetz-ocb-00.txt
    cs = CryptStateOCB2()
    cs.set_key(rawkey, rawkey, rawkey)

    _, tag = ocb_encrypt(cs._aes, bytes(), rawkey)

    blanktag = bytes(
        (
            0xBF,
            0x31,
            0x08,
            0x13,
            0x07,
            0x73,
            0xAD,
            0x5E,
            0xC7,
            0x0E,
            0xC6,
            0x9E,
            0x78,
            0x75,
            0xA7,
            0xB0,
        )
    )
    assert len(blanktag) == AES_BLOCK_SIZE

    assert tag == blanktag

    source = bytes(range(40))
    crypt, tag = ocb_encrypt(cs._aes, source, rawkey)
    longtag = bytes(
        (
            0x9D,
            0xB0,
            0xCD,
            0xF8,
            0x80,
            0xF7,
            0x3E,
            0x3E,
            0x10,
            0xD4,
            0xEB,
            0x32,
            0x17,
            0x76,
            0x66,
            0x88,
        )
    )
    crypted = bytes(
        (
            0xF7,
            0x5D,
            0x6B,
            0xC8,
            0xB4,
            0xDC,
            0x8D,
            0x66,
            0xB8,
            0x36,
            0xA2,
            0xB0,
            0x8B,
            0x32,
            0xA6,
            0x36,
            0x9F,
            0x1C,
            0xD3,
            0xC5,
            0x22,
            0x8D,
            0x79,
            0xFD,
            0x6C,
            0x26,
            0x7F,
            0x5F,
            0x6A,
            0xA7,
            0xB2,
            0x31,
            0xC7,
            0xDF,
            0xB9,
            0xD5,
            0x99,
            0x51,
            0xAE,
            0x9C,
        )
    )

    assert tag == longtag
    assert crypt[: len(crypted)] == crypted


def test_authcrypt(rawkey: bytes, nonce: bytes) -> None:
    cs = CryptStateOCB2()
    for ll in range(128):
        cs.set_key(rawkey, nonce, nonce)
        src = bytes((i + 1 for i in range(ll)))

        encrypted, enctag = ocb_encrypt(cs._aes, src, nonce)
        decrypted, dectag = ocb_decrypt(cs._aes, encrypted, nonce, len(src))

        assert enctag == dectag
        assert src == decrypted


def test_xexstarAttack(rawkey: bytes, nonce: bytes) -> None:
    """Test prevention of the attack described in section 4.1 of https://eprint.iacr.org/2019/311"""
    cs = CryptStateOCB2()
    cs.set_key(rawkey, nonce, nonce)

    # Set first block to `len(secondBlock)`
    # Set second block to arbitrary value
    src = bytearray(AES_BLOCK_SIZE) + bytearray([42] * AES_BLOCK_SIZE)
    src[AES_BLOCK_SIZE - 1] = AES_BLOCK_SIZE * 8
    print(src)

    with pytest.raises(EncryptFailedException):
        ocb_encrypt(cs._aes, src, nonce)
    encrypted, raw_enctag = ocb_encrypt(cs._aes, src, nonce, insecure=True)

    # Perform the attack
    encrypted = bytearray(encrypted)
    enctag: bytearray = bytearray(raw_enctag)
    encrypted[AES_BLOCK_SIZE - 1] ^= AES_BLOCK_SIZE * 8
    for i in range(AES_BLOCK_SIZE):
        enctag[i] = src[AES_BLOCK_SIZE + i] ^ encrypted[AES_BLOCK_SIZE + i]

    with pytest.raises(DecryptFailedException):
        dc, dct = ocb_decrypt(cs._aes, encrypted, nonce, AES_BLOCK_SIZE)
        print(dc, dct, enctag == dct)
    decrypted, dectag = ocb_decrypt(cs._aes, encrypted, nonce, AES_BLOCK_SIZE, insecure=True)

    # Verify forged tag (should match if attack is properly implemented)
    assert enctag == dectag


def test_tamper(rawkey: bytes, nonce: bytes) -> None:
    cs = CryptStateOCB2()
    cs.set_key(rawkey, nonce, nonce)

    msg = "It was a funky funky town!".encode("ascii")
    encrypted = bytearray(cs.encrypt(msg))

    for i in range(len(msg) * 8):
        encrypted[i // 8] ^= 1 << (i % 8)
        with pytest.raises(DecryptFailedException):
            cs.decrypt(encrypted, len(msg))
        encrypted[i // 8] ^= 1 << (i % 8)
    cs.decrypt(encrypted, len(msg))
