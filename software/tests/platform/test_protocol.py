import pytest

from shuffy.core.protocol import Decoder, ProtocolError, encode_frame, encode_json


def test_round_trip_in_single_bytes():
    data = encode_json({"type": "hello", "name": "é"}) + encode_frame(b"\x80" * 1024)
    decoder, out = Decoder(), []
    for i in range(len(data)):
        out += decoder.feed(data[i:i + 1])
    assert out == [{"type": "hello", "name": "é"}, b"\x80" * 1024]


def test_two_messages_in_one_read():
    data = encode_json({"type": "a"}) + encode_json({"type": "b"})
    assert Decoder().feed(data) == [{"type": "a"}, {"type": "b"}]


def test_wrong_frame_size_is_refused_when_sending():
    with pytest.raises(ValueError):
        encode_frame(b"\x00" * 1023)


@pytest.mark.parametrize("bad", [
    pytest.param(b"\x00\x00\x00\x02J[]", id="not an object"),
    pytest.param(b"\x00\x00\x00\x02J{}", id="no type"),
    pytest.param(b"\x00\x00\x00\x0aJ{\"type\":1}", id="type is not text"),
    pytest.param(b"\x00\x00\x00\x02J\xff\xff", id="not UTF-8"),
    pytest.param(b"\x00\x00\x00\x01X0", id="unknown kind"),
    pytest.param(b"\x00\x00\x00\x01F0", id="short frame"),
    pytest.param((65537).to_bytes(4, "big") + b"J", id="too long, refused before the content"),
    pytest.param((60000).to_bytes(4, "big") + b"J" + b"[" * 60000, id="nested too deep"),
])
def test_rubbish_raises(bad):
    with pytest.raises(ProtocolError):
        Decoder().feed(bad)
