from InstaAddict.core.views import PostsViewList

APP = "com.instagram.android:id/"


def _node(rid, text, top, bottom, left, right):
    return {
        "resource_id": rid,
        "text": text,
        "bounds": {"top": top, "bottom": bottom, "left": left, "right": right},
    }


def test_count_found_when_button_is_taller_than_heart():
    # IG 457 on a 720px-wide screen: 36px heart inside a 68px count button.
    nodes = [
        _node(APP + "row_feed_button_like", "", 1236, 1272, 18, 54),
        _node("", "27", 1220, 1288, 60, 83),
        _node(APP + "row_feed_button_comment", "", 1220, 1288, 101, 137),
    ]
    assert PostsViewList._find_like_count_button(nodes)["text"] == "27"


def test_abbreviated_count_is_returned_as_text():
    nodes = [
        _node(APP + "row_feed_button_like", "", 1236, 1272, 18, 54),
        _node("", "13K", 1220, 1288, 60, 95),
    ]
    assert PostsViewList._find_like_count_button(nodes)["text"] == "13K"


def test_comment_count_is_not_taken_for_like_count():
    nodes = [
        _node(APP + "row_feed_button_like", "", 1287, 1323, 18, 54),
        _node("", "6", 1271, 1339, 158, 171),
    ]
    assert PostsViewList._find_like_count_button(nodes) is None


def test_count_of_another_row_is_ignored():
    nodes = [
        _node(APP + "row_feed_button_like", "", 478, 514, 18, 54),
        _node("", "255", 1271, 1339, 60, 98),
    ]
    assert PostsViewList._find_like_count_button(nodes) is None
