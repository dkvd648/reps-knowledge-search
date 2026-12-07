"""Small text helpers for chunking and citations. Not used for routing or guardrails."""

import hashlib
import uuid

POINT_NAMESPACE = uuid.UUID("6f9c2a4e-8b1d-4c7a-9e3f-2a6b8c0d1e45")


def point_id(asset_id: str, locator: str) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, f"{asset_id}:{locator}"))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def token_count(text: str) -> int:
    return len(text.split())


def file_stem(file_name: str) -> str:
    if file_name.endswith(".json"):
        return file_name[: -len(".json")]
    return file_name


def timestamp_to_seconds(value: str) -> float:
    parts = value.strip().split(":")
    if not parts or any(not part.isdigit() for part in parts):
        raise ValueError(f"Unreadable timestamp: {value}")
    nums = [int(part) for part in parts]
    if len(nums) == 3:
        return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    if len(nums) == 2:
        return float(nums[0] * 60 + nums[1])
    return float(nums[0])


def format_clock(seconds: float) -> str:
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def timestamp_label(start_sec: float, end_sec: float) -> str:
    return f"{format_clock(start_sec)} - {format_clock(end_sec)}"


def snippet(text: str, limit: int = 320) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rstrip() + "…"
