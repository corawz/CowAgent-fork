"""A refused media bubble must not be reported as delivered.

``_post_send_msg`` returns a non-zero ``errcode`` in an HTTP 200 body, so a
sender that drops the verdict leaves ``send`` returning normally: the scheduler
reads that as delivered and ``ChatChannel._send`` never retries. The text
branch of ``send`` already raises in this situation.
"""
import io
from unittest.mock import Mock

import pytest

from bridge.reply import Reply, ReplyType
from channel.wechat_kf import wechat_kf_channel

REFUSED = {"errcode": 95009, "errmsg": "no active session with the user"}
ACCEPTED = {"errcode": 0, "errmsg": "ok"}


def _make_channel():
    channel = wechat_kf_channel.WechatKfChannel.__wrapped__.__new__(
        wechat_kf_channel.WechatKfChannel.__wrapped__
    )
    channel.client = Mock()
    channel.client.media.upload.return_value = {"media_id": "media-1"}
    channel._send_voice = Mock(return_value=ACCEPTED)
    channel._send_image = Mock(return_value=ACCEPTED)
    channel._send_video = Mock(return_value=ACCEPTED)
    channel._send_file = Mock(return_value=ACCEPTED)
    channel._send_text = Mock(return_value=ACCEPTED)
    return channel


def _make_context():
    ctx = Mock()
    ctx.kwargs = {}
    data = {
        "receiver": "user-1",
        "external_userid": "ext-user-1",
        "open_kfid": "kf-1",
    }
    ctx.__getitem__ = lambda _self, k: data[k]
    ctx.get = lambda k, default=None: data.get(k, default)
    return ctx


def _image_reply():
    return Reply(ReplyType.IMAGE, io.BytesIO(b"\x89PNG\r\n\x1a\npayload"))


def test_a_refused_image_raises():
    channel = _make_channel()
    channel._send_image.return_value = REFUSED

    with pytest.raises(RuntimeError) as excinfo:
        channel.send(_image_reply(), _make_context())

    assert "95009" in str(excinfo.value)


def test_an_accepted_image_still_returns_quietly():
    channel = _make_channel()

    channel.send(_image_reply(), _make_context())

    channel._send_image.assert_called_once()


def test_a_non_dict_response_is_left_alone():
    """Existing tests stub the senders with a bare Mock; that is not a refusal."""
    channel = _make_channel()
    channel._send_image.return_value = Mock()

    channel.send(_image_reply(), _make_context())


def test_voice_raises_only_when_every_part_was_refused(monkeypatch, tmp_path):
    amr = tmp_path / "voice.amr"
    amr.write_bytes(b"#!AMR\n")
    monkeypatch.setattr(wechat_kf_channel, "any_to_amr", lambda _src, dst: dst)
    monkeypatch.setattr(
        wechat_kf_channel, "split_audio", lambda path, _ms: (1000, [str(amr), str(amr)])
    )
    monkeypatch.setattr(wechat_kf_channel.time, "sleep", lambda _s: None)

    channel = _make_channel()
    channel._send_voice.side_effect = [REFUSED, ACCEPTED]
    # One part reached the user, and a retry would repeat it: log, do not raise.
    channel.send(Reply(ReplyType.VOICE, str(amr)), _make_context())

    channel = _make_channel()
    channel._send_voice.side_effect = [REFUSED, REFUSED]
    with pytest.raises(RuntimeError):
        channel.send(Reply(ReplyType.VOICE, str(amr)), _make_context())
