"""Page cursors: where the last page stopped, as an opaque string.

Keyset paging: the next page asks for rows *after* the last row's sort key, which an index finds
directly. OFFSET would make the database count past every earlier row, getting slower page by page,
and rows added meanwhile would shift the pages.
"""
import base64
import binascii
import json

ROW_KEY = (str, int, int)                 # source_file, source_row, raw_id
REJECTION_KEY = (str, int, int, str | None)  # ... and the column (None for duplicate_id)


class InvalidCursor(ValueError):
    """The cursor wasn't one we handed out."""


def encode_cursor(key: tuple) -> str:
    text = json.dumps(list(key), separators=(",", ":"))
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, shape: tuple) -> tuple:
    try:
        key = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise InvalidCursor(cursor) from None
    if not isinstance(key, list) or len(key) != len(shape):
        raise InvalidCursor(cursor)
    for value, expected in zip(key, shape):
        # bool is a kind of int in Python, but true is not a row number
        if isinstance(value, bool) or not isinstance(value, expected):
            raise InvalidCursor(cursor)
        if isinstance(value, str) and "\x00" in value:  # we never hand out such a cursor
            raise InvalidCursor(cursor)
    return tuple(key)
