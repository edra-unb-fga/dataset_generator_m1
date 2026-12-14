import argparse
import json
from pathlib import Path

from . import compare, replay


def main():
    parser = argparse.ArgumentParser(prog="vision-runs")
    cmd = parser.add_subparsers(dest="command", required=True)
    for name in ("replay", "compare"):
        sub = cmd.add_parser(name)
        sub.add_argument("dataset", type=Path)
        sub.add_argument("runs", nargs=1 if name == "replay" else 2, type=Path)
        sub.add_argument("--threshold", type=float, default=0.25)
    sub = cmd.add_parser("train")
    for arg in ("dataset", "weights", "recipe", "output"):
        sub.add_argument(arg, type=Path)
    cmd.add_parser("verify").add_argument("manifest", type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        from .storage import verify_manifest

        try:
            print(json.dumps({"verified": verify_manifest(args.manifest)}))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        return
    if args.command == "train":
        from .train import train

        return train(args.dataset, args.weights, args.recipe, args.output)
    fn = replay if args.command == "replay" else compare
    try:
        print(
            json.dumps(
                fn(
                    json.loads(args.dataset.read_text()),
                    *(json.loads(p.read_text()) for p in args.runs),
                    threshold=args.threshold,
                )
            )
        )
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
