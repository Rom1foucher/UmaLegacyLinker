from __future__ import annotations

from uma_legacy_linker.local_image_paths import LOCAL_IMAGE_KINDS


def _positive_integer(value: object) -> int | None:
    try:
        integer = int(value)
    except (TypeError, ValueError):
        return None
    return integer if integer > 0 else None


def trainee_asset_id(card_id: object) -> int | None:
    """Return the card ID used by the local costume portrait bundle."""

    resolved = _positive_integer(card_id)
    if resolved is None or resolved // 100 <= 0:
        return None
    return resolved


def skill_asset_id(skill_id: object) -> int | None:
    """Return a local skill icon ID."""

    return _positive_integer(skill_id)


def race_asset_id(race_id: object) -> int | None:
    """Return a local G1 banner ID."""

    return _positive_integer(race_id)


def image_asset_key(kind: str, asset_id: object) -> str | None:
    """Return the stable in-memory key for a local game image."""

    resolved = _positive_integer(asset_id)
    if kind not in LOCAL_IMAGE_KINDS or resolved is None:
        return None
    return f"{kind}:{resolved}"
