"""Build a checked handoff with no private media or training dependencies."""

import hashlib
import json
import sys
import zipfile
from pathlib import Path

from vision_runs import digest, identity, snapshot


def build(root):
    directory = Path(__file__).resolve().parents[1] / "pi5"
    files = {p.name: p for p in [*directory.glob("*.py"), directory / "README.md"]}
    metadata = {}
    checkpoints = {}
    for task in ("pad", "bag"):
        with zipfile.ZipFile(root / f"{task}.zip") as archive:
            checkpoints[task] = hashlib.sha256(archive.read(f"{task}.pt")).hexdigest()
    for task, size in [("pad", 256), ("pad", 192), ("bag", 192)]:
        data = json.loads((root / f"{task}.json").read_text())
        if data != snapshot(data["task"], data["classes"], data["samples"]):
            raise ValueError("Snapshot mismatch")
        for fmt in ["litert8", "ncnn32"]:
            name = f"{fmt}_{size}/{task}"
            folder = root / "models" / name
            spec = json.loads((folder / "record.json").read_text())
            if spec.get("checkpoint") != checkpoints[task]:
                raise ValueError("Checkpoint mismatch")
            if spec["dataset_sha256"] != data["dataset_sha256"] or spec["settings"][
                "format"
            ] != ("litert" if fmt == "litert8" else "ncnn"):
                raise ValueError(name)
            if spec["settings"]["imgsz"] != size or spec["settings"]["quantize"] != (
                8 if fmt == "litert8" else 32
            ):
                raise ValueError(name)
            if fmt == "litert8":
                if not spec["int8_tensors"]:
                    raise ValueError(name)
                if spec["calibration"] != identity(
                    [s for s in data["samples"] if s["split"] == "train"]
                ):
                    raise ValueError("Calibration mismatch")
            if spec.get("classes") != data["classes"]:
                raise ValueError("Export class map mismatch")
            spec["settings"].pop("data", None)
            expected = {".tflite"} if fmt == "litert8" else {".bin", ".param"}
            if {Path(f).suffix for f in spec["hashes"]} != expected or len(
                spec["hashes"]
            ) != len(expected):
                raise ValueError("Unexpected runtime files")
            for f, sha in spec["hashes"].items():
                if Path(f).name != f:
                    raise ValueError("Invalid runtime path")
                if digest(folder / f) != sha:
                    raise ValueError(f)
                files[f"{name}/{f}"] = folder / f
            metadata[name] = spec
    contents = {name: path.read_bytes() for name, path in files.items()}
    contents["models.json"] = json.dumps(metadata, indent=2, sort_keys=True).encode()
    contents["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(contents.items())
    ).encode()
    with zipfile.ZipFile(root / "pi5-kit.zip", "w") as z:
        for name, data in sorted(contents.items()):
            info = zipfile.ZipInfo("pi5-kit/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    print(digest(root / "pi5-kit.zip"))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
