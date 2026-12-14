# Private study storage

The public [synthetic replay](../../packages/vision_runs/examples/README.md) works on a
clean checkout with Python alone. The historical studies require permission to use the
private media and weights. Keep them outside Git. Never put account identifiers, links to
private files, credentials or machine-specific paths in a commit.

## Choose a location

Use a local folder or a mounted folder. The archive and extracted outputs can live on
different devices. For Colab, mount Drive in your own notebook if desired, copy the
selected files to worker-local scratch space, and verify before training. A user-authorized
Drive integration can also upload or download selected files. It is optional at runtime.

```sh
export PYTHONPATH="$PWD/packages/vision_runs/src:$PWD/experiments/detectors/pi5"
export VISION_OUTPUT_ROOT="/your/working/directory/outputs"
archive="/your/private/archive"
python -m vision_runs verify "$archive/SHA256SUMS"
```

Use an absolute VISION_OUTPUT_ROOT to share a tree across working directories. It defaults
to ./outputs. The historical registry, preparation and negative probe read from this root.
Pass a separate, fresh destination to each command. Training and device programs accept
paths directly. The offline preservation utility needs the original Lipobag worktree.

## Restore the first private archive

Work from a trusted copy in a fresh directory. Read RESTORE.md and check SHA256SUMS.
Reassemble the two split ZIPs in filename order, then check ORIGINALS.sha256.
The review frames are a separate supplement checked with FRAMES.sha256.
A checksum can detect corruption but cannot establish who supplied a model.

```sh
python -m vision_runs verify "$archive/ORIGINALS.sha256"
python -m vision_runs verify "$archive/FRAMES.sha256"
```

Extract the checkpoint, baked asset, results and review frame ZIPs under the parent of
the chosen outputs directory. Each contains paths beginning with outputs/. If your
directory has another name, rename the extracted tree before use. Keep the raw dataset
ZIPs intact under the following relative names.

| Input | Destination below VISION_OUTPUT_ROOT |
| --- | --- |
| pad-real.zip, pad-physical.zip, pad-planar.zip | pad-next/real.zip, pad-next/physical.zip, pad-next/planar.zip |
| bag-real.zip, bag-synthetic.zip | experiments/lipobag-v3/curated.zip, experiments/lipobag-v3/synthetic.zip |
| field-masked.zip | Optional saved reference for field.zip in a staged attempt |

Run [baseline replay and staging](README.md) and compare the resulting identities to
the [study report](../../docs/experiments/pi5-v1.md). Use the current repository scripts.
Archived scripts provide provenance and can contain stale paths or preprocessing.
The archive excludes source videos, transient workers and environments. Store new
attempts separately. Verify hashes and a restore before proposing local cleanup.
