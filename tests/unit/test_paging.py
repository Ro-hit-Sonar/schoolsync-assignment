import pytest

from app.services.paging import REJECTION_KEY, ROW_KEY, InvalidCursor, decode_cursor, encode_cursor


@pytest.mark.parametrize("key, shape", [
    (("gv_attendance_term1.csv", 3, 42), ROW_KEY),
    (("Sunrise Attendance Jun-Nov.csv", 7, 1), ROW_KEY),
    (("f.csv", 1, 9, "Marks"), REJECTION_KEY),
    (("f.csv", 1, 9, None), REJECTION_KEY),  # duplicate_id has no column
    (("ünïcode — file.xlsx", 1, 1), ROW_KEY),
])
def test_a_cursor_round_trips(key, shape):
    cursor = encode_cursor(key)
    assert cursor.isascii() and "=" not in cursor and "/" not in cursor and "+" not in cursor  # safe in a URL
    assert decode_cursor(cursor, shape) == key


@pytest.mark.parametrize("cursor", [
    "", "not base64!", "%%%", encode_cursor(("f.csv", 1)), encode_cursor(("f.csv", "1", 2)),
    encode_cursor(("f.csv", True, 2)), encode_cursor((1, 1, 1)), encode_cursor(("f.csv", 1, 1.5)),
    "e30",  # {} in base64
    encode_cursor(("f\x00.csv", 1, 1)),  # a NUL can't be in a file name we stored
])
def test_anything_else_is_an_invalid_cursor(cursor):
    with pytest.raises(InvalidCursor):
        decode_cursor(cursor, ROW_KEY)


def test_a_row_cursor_is_not_a_rejection_cursor():
    with pytest.raises(InvalidCursor):
        decode_cursor(encode_cursor(("f.csv", 1, 1)), REJECTION_KEY)
