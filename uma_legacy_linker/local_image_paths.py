from __future__ import annotations

from pathlib import Path


LOCAL_IMAGE_KINDS = frozenset({"trainee", "skill", "race"})


def local_game_image_path(
    cache_dir: str | Path, kind: str, asset_id: object
) -> Path:
    """Return a stable path for an image decoded from the user’s game files."""

    if kind not in LOCAL_IMAGE_KINDS:
        raise ValueError(f"Unknown local image kind: {kind}")
    try:
        resolved_id = int(asset_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("A local image ID must be an integer.") from exc
    if resolved_id <= 0:
        raise ValueError("A local image ID must be positive.")
    filename = (
        f"{kind}_v2_{resolved_id}.png"
        if kind == "trainee"
        else f"{kind}_{resolved_id}.png"
    )
    return Path(cache_dir) / "local-game" / filename
