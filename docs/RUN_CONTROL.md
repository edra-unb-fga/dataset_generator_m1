# Run control

Generation pools expose a durable coordinator state in `control.json` and an append-only audit trail in
`control-events.jsonl`. These files belong to the pool and are safe to inspect from another terminal.

```powershell
uv run python -m dataset_generator_m1 run status outputs/my-run
uv run python -m dataset_generator_m1 run inspect outputs/my-run
uv run python -m dataset_generator_m1 run pause outputs/my-run
uv run python -m dataset_generator_m1 run continue outputs/my-run
uv run python -m dataset_generator_m1 run stop outputs/my-run
```

Interactive live/full displays on Windows and POSIX terminals accept `p` to pause or continue and `s` to
request a graceful stop. The Controls panel advertises keys only when the platform adapter is active;
otherwise it points to the external `run` commands. `Ctrl+C` interrupts normally, and a second interrupt
during worker shutdown forces termination. POSIX terminal mode is restored after completion, failure, or
interruption.

## State and checkpoint behavior

Generation holds an OS-backed exclusive lease in `coordinator.lock` before recovering journals or
writing pool artifacts. The lock file persists; do not delete it to recover a run. The operating system
releases ownership when the coordinator exits or is terminated. `run status` reports active, inactive,
uncertain, or historical unrecorded ownership. Resume refuses an active owner; after termination,
explicit `generate --resume` reacquires ownership before recovery. A pool may be
moved to another computer and resumed there, but never run it from two computers at once: the lock
protects a pool only on one computer.

- `pause` changes the desired state immediately. The coordinator finishes its current sample or bounded
  process-worker batch, reports `draining`, checkpoints committed results, and then becomes `paused`.
- A paused coordinator stays alive but schedules no work. `continue` resumes that same process.
- `stop` drains bounded in-flight work, writes an `interrupted` summary, and exits with a resumable pool.
- `generate --resume` checks that the scenes and asset files are unchanged, then makes the missing images.
  It also repairs readable JSONL streams from their per-record atomic journals.
- Complete, interrupted, and failed runs reject further external control requests. An explicit resume may
  reopen a run for repair or remaining work.

### What may change when resuming

| Setting | On resume |
|---|---|
| Image count | May increase. `run.json` records the new target and lists each increase under `growth`. |
| Workers, telemetry, QA, label, tags, run limits | May change. QA settings apply only to newly made images; the original label stays in file names. |
| Location of the checkout or settings files | May change. |
| Seed, image size, appearance, sampling or any other scene setting | Refused. |
| Artwork, backgrounds or their metadata | Refused. |
| Renderer version | Refused. |

Resume reads back every saved image and mask. It makes missing or damaged ones again in the same slot, and
lists them under `resume.damaged_slots` in `summary.json`. Repeating a slot with the same library versions
gives the same image. If NumPy, OpenCV, Albumentations or Pillow changed since the pool started,
`resume.software_changes` lists the versions, because new images may differ slightly.

Live throughput and ETA use active coordinator time only; paused time is reported separately. On resume,
the ETA window starts after historical records are replayed, so prior samples are not counted as newly
instantaneous work.

Continuous resource monitoring remains active during pause and records `run_state: paused`; those samples
do not add to active generation time. Success, failure, graceful stop, interruption, and resume each flush
their monitor session into `metrics.jsonl`. The live Performance panel distinguishes latest aggregate
resources from persistent peaks.

Quiet and JSON generation use the same state files but never read terminal keys. Control them from another
terminal with the `run` commands. The control record is atomically replaced and requests/transitions are
serialized; the event log records actor, sequence, desired state, actual state, and timestamps.

`run inspect` is read-only but deeper than `status`: it checks manifest, summary, and JSONL consistency;
decodes every image; verifies dimensions and annotation bounds; compares terminal state; and resolves every
local QA link. It returns structured findings in JSON mode and is the integrity seam reused by full CI and
the guided results dashboard.
