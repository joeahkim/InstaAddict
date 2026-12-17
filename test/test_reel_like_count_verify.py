from types import SimpleNamespace

import pytest

from InstaAddict.core import views

CLS = next(
    c for c in vars(views).values() if isinstance(c, type) and "like_video" in vars(c)
)


class _Node:
    def __init__(self, text):
        self.text = text

    def exists(self, timeout=None):
        return self.text is not None

    def get_text(self):
        return self.text


class _Device:
    """Returns the given texts one per find(); the last one repeats."""

    def __init__(self, texts):
        self.texts = list(texts)

    def find(self, **kwargs):
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return _Node(text)


class _Heart:
    def __init__(self):
        self.clicks = 0

    def click(self):
        self.clicks += 1


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    monkeypatch.setattr(
        views,
        "ResourceID",
        SimpleNamespace(LIKE_COUNT="x:id/like_count"),
        raising=False,
    )
    monkeypatch.setattr(views, "sleep", lambda s: None, raising=False)
    monkeypatch.setattr(
        views.DeviceFacade, "sleep_mode", staticmethod(lambda *a, **k: None)
    )
    monkeypatch.setattr(
        views, "UniversalActions", SimpleNamespace(detect_block=lambda d: None)
    )


def _view(texts, heart_present=True, monkeypatch=None):
    obj = CLS.__new__(CLS)
    obj.device = _Device(texts)
    return obj


@pytest.mark.parametrize(
    "text,heart,expected",
    [
        ("Like number is 344. View likes", True, 344),
        ("Like number is 1,234. View likes", True, 1234),
        ("Like number is13. View likes", True, 13),
        ("Like number is 13K. View likes", True, None),
        ("Like", True, 0),
        (None, True, 0),
        (None, False, None),
    ],
)
def test_reel_like_count(monkeypatch, text, heart, expected):
    monkeypatch.setattr(
        views,
        "find_reels_like_button",
        lambda device: _Node("" if heart else None),
        raising=False,
    )
    assert _view([text])._reel_like_count() == expected


def test_count_rising_is_detected():
    like = "Like number is {}. View likes"
    view = _view([like.format(344), like.format(344), like.format(345)])
    assert view._like_count_rose_above(344) is True


def test_count_not_rising_is_false():
    view = _view(["Like number is 344. View likes"])
    assert view._like_count_rose_above(344, tries=4) is False


def _heart_view(counts):
    obj = CLS.__new__(CLS)
    obj.device = object()
    seq = list(counts)
    obj._reel_like_count = lambda: seq.pop(0) if len(seq) > 1 else seq[0]
    return obj


def test_heart_tap_verified_by_count_rise():
    heart = _Heart()
    assert _heart_view([344, 344, 345])._like_reel_with_heart(heart) is True
    assert heart.clicks == 1


def test_zero_like_reel_is_verified():
    heart = _Heart()
    assert _heart_view([0, 0, 1])._like_reel_with_heart(heart) is True
    assert heart.clicks == 1


def test_no_rise_fails_without_a_second_tap():
    heart = _Heart()
    assert _heart_view([344])._like_reel_with_heart(heart) is False
    assert heart.clicks == 1


def test_unreadable_count_assumes_success_with_one_tap():
    heart = _Heart()
    assert _heart_view([None])._like_reel_with_heart(heart) is True
    assert heart.clicks == 1
