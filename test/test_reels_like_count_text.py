import pytest

from InstaAddict.core import views


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Like number is 6347. View likes", 6347),  # IG 457 (space after "is")
        ("Like number is328. View likes", 328),  # older builds (no space)
        ("Like number is 1,234. View likes", 1234),
        ("Like number is 1.5K. View likes", 1500),
        ("Like number is 2.5M. View likes", 2_500_000),
    ],
)
def test_reels_like_count_button_text(text, expected):
    obj = views.PostsViewList.__new__(views.PostsViewList)
    assert obj._get_number_of_likers_from_text(text) == expected
