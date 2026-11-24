"""Canonical checksums for versioned documents (docs/route_graph_format.md §3)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

CHECKSUM_KEY = "checksum"


def canonical_json(doc: dict[str, Any]) -> bytes:
    body = {k: v for k, v in doc.items() if k != CHECKSUM_KEY}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return text.encode("utf-8")


def compute_checksum(doc: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(doc)).hexdigest()


def verify_checksum(doc: dict[str, Any]) -> bool:
    expected = doc.get(CHECKSUM_KEY)
    return isinstance(expected, str) and expected == compute_checksum(doc)
