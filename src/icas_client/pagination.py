from __future__ import annotations

import base64
import json
from typing import Sequence


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode()


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return int(data.get("o", 0))
    except Exception:
        return 0


def page(items: Sequence[object], limit: int, cursor: str | None, cap: int) -> dict:
    limit = min(max(int(limit or 10), 1), cap)
    offset = decode_cursor(cursor)
    chunk = list(items[offset : offset + limit])
    nxt = offset + limit
    out: dict = {"data": chunk}
    if nxt < len(items):
        out["cursor"] = encode_cursor(nxt)
    return out
