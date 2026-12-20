# Development record

The public export covers two developer sessions, 86 training children and nine preflight sessions. It retains the failed start that never reached the model. The 97 original session seals cover 60,706 events. The 86 starts use 50 distinct released task and seed combinations. All failed and interrupted attempts count.

## Download and verify

The development logs are distributed separately from the Git history. For the Hybrid R10 release, open this repository’s **Releases** page and select **v1.0**. Until the release is published, the archives are available only to the authors locally.

Download `development.tar.gz` and all four `access-01.tar.gz` through `access-04.tar.gz` files into `records/`. Use the [checksums](SHA256SUMS) from the matching source revision. The automatic source ZIP and tarball contain only the tracked repository files.

## Unpack

From the repository root, verify the five downloads and extract them into a new directory outside the checkout. If the files are elsewhere, use `verify.py --archives /path/to/downloads` and adjust the extraction paths.

```bash
/usr/bin/python3 -IB verify.py --archives
OUT="$(mktemp -d)"
mkdir "$OUT/development" "$OUT/access"
tar -xzf records/development.tar.gz -C "$OUT/development"
for archive in records/access-*.tar.gz; do
    tar -xzf "$archive" -C "$OUT/access"
done
```

## Follow an attempt

The extracted development archive includes `training-versions.csv` and `training-resources.json` for version and resource summaries.

1. Use `training-episodes.json` for a chronological list. Match its `episode_id` to `ledger.json` → `rows`. The task, training seed, ordinal, revision and timestamp identify a counted start.
2. Open `feedback/<id>/summary.json` and `events.jsonl`. Tool output is in `robot-tools.jsonl`. An empty tool log is valid for a failure before model startup.
3. Locate the developer event `replay_artifacts` with that ticket. Its robot child identifies the corresponding `episodes/<child>` directory. The session's `events.jsonl` retains the prompt, tool exchanges, bindings and timestamps. Visible model messages and CLI outcomes are in `cli.jsonl`. Command directories include the command invocation and captured output.
4. Look up the code ID under `revisions/<revision>.json`. Each value contains SHA-256, original file mode and size. Read the file in `objects/<sha256>` for the exact source. The 39 manifests share objects. Optional research images are referenced by original hash and filename.
5. Match an access trace by relative name in the separate access export. Each compressed TSV has PID, Unix timestamp, syscall, path ID and result. Resolve the ID in `paths.json`. The index records first quoted pathname arguments with available return codes. Unresolved returns are marked `?`. The original trace hashes are in `sources.json`. This index supplements the full tool/text logs and does not reconstruct every syscall argument.

## Disclosure

Only copies were processed. Local machine identifiers, personal paths and credentials were scrubbed. Images and truncated binary fragments may be represented by content digests. Raw trajectories, H5 data, provider-internal session files and unfiltered process traces are excluded. The original event chain references and tip hashes refer to the unmodified originals. The published copies have their own archive checksums. Some system and sandbox paths in the text logs are normalized by the benchmark privacy helper. The access index preserves more path detail.

The [published training summary](../provenance/training-tasks.csv) and [frozen ledger](../provenance/ledger.json) are also directly readable in this repository. The official input documents and their revision are indexed under `inputs/evidence/setup/docs.json`. Only the entries mapped to `inputs/docs` were developer-facing. Files mapped to the operator are for oversight.
