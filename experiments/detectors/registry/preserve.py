"""Private snapshot. Run from the repository root, targeting an ignored directory."""

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from vision_runs.storage import output_root


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def preserve(output):
    target = Path(output).resolve()
    target.relative_to(output_root())
    target.mkdir(parents=True, exist_ok=True)
    wt = Path(".worktrees/lipobag-study")
    files = git(wt, "diff", "HEAD", "--name-only").splitlines()
    files += git(wt, "ls-files", "--others", "--exclude-standard").splitlines()
    sources = {f"overlay/{f}": wt / f for f in files}
    studies = [
        (output_root() / "pad-next"),
        *sorted((output_root() / "experiments").glob("lipobag-*")),
    ]
    inputs = {}
    for study in studies:
        for f in sorted(study.rglob("*")):
            if not f.is_file() or f.is_symlink() or "pi" in f.relative_to(study).parts:
                continue
            if f.suffix in {".pt", ".zip"}:
                inputs[str(f.relative_to(output_root()))] = {
                    "bytes": f.stat().st_size,
                    "sha256": digest(f),
                }
            if (
                f.suffix in {".py", ".sh", ".md", ".yaml", ".json", ".toml"}
                and len(f.relative_to(study).parts) <= 2
            ):
                sources[str(Path("outputs") / f.relative_to(output_root()))] = f
    with zipfile.ZipFile(
        target / "private-sources.zip", "x", zipfile.ZIP_DEFLATED
    ) as archive:
        for name, path in sorted(sources.items()):
            archive.write(path, name)
    meta = {
        "base": git(wt, "rev-parse", "HEAD"),
        "files": {n: digest(p) for n, p in sources.items()},
        "worktrees": git(".", "worktree", "list", "--porcelain"),
        "artifacts": inputs,
    }
    with zipfile.ZipFile(target / "private-sources.zip") as archive:
        for name, sha in meta["files"].items():
            if hashlib.sha256(archive.read(name)).hexdigest() != sha:
                raise ValueError(name)
    (target / "inventory.json").write_text(json.dumps(meta, indent=2))
    print(len(sources), "verified source files,", len(inputs), "artifact fingerprints")


if __name__ == "__main__":
    preserve(sys.argv[1])
