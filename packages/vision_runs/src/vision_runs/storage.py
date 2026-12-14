"""Offline artifact roots and verification. No cloud account is required."""

import os
from pathlib import Path

from . import digest, require_hash


def output_root(path=None):
    return (
        Path(path or os.environ.get("VISION_OUTPUT_ROOT") or "outputs")
        .expanduser()
        .resolve()
    )


def verify_manifest(manifest):
    """Read standard sha256sum text relative to the manifest directory."""
    manifest = Path(manifest)
    root = manifest.parent.resolve()
    verified = set()
    for line in manifest.read_text(encoding="utf-8").splitlines():
        sha, name = line.split("  ", 1)
        require_hash(sha)
        path = (root / name).resolve()
        path.relative_to(root)
        if not name or Path(name).is_absolute() or path in verified:
            raise ValueError("Expected unique relative paths")
        if digest(path) != sha:
            raise ValueError(f"Artifact hash mismatch for {name}")
        verified.add(path)
    if not verified:
        raise ValueError("Empty manifest")
    return len(verified)
