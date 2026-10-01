# Two-video decoder repair — 2026-10-01

## Root cause and correction

Both exact processed pilot MP4s passed checksum verification, FFprobe and complete null decoding in the original pinned Linux image. Coarse extraction and short refinement also passed with SigLIP2 resident. Complete analysis reproduced the failure in the dense refinement filter: FFmpeg rejected a long, flat sum in its `select` expression and returned `Cannot allocate memory` after `Error while parsing expression`.

The correction balances the same selection expression into a shallow tree. It preserves actual PTS and does not reduce samples, relax decode checks, change models, increase resources, or rewrite listing media. Each extraction pass now has an isolated temporary directory, cleaned even when consumption stops early.

The corrected pinned FFmpeg 5.1.9 image extracted 365 dense refinement frames for pilot 1 and 352 for pilot 2 with the model resident. Beginning/middle/end frames were inspected locally: both remain upright portrait frames with their original content.

## Production rollout

Additive migrations, in order:

1. `20261001140000_listing_chapter_decoder_diagnostics.sql`
2. `20261001150000_listing_chapter_failure_metrics.sql`
3. `20261001160000_listing_chapter_engine_rollout.sql`

These follow the existing `20261001120000_listing_chapter_exact_input_hold.sql`.

The engine rollout RPC requires paused admission, disabled publication, an exact expected engine hash, and no active attempts. It records the transition, clears engine-dependent qualification, and leaves recipe/model identity unchanged. It does not rewrite previous attempt records.

`operator.py rollout-engine CONFIG --expected OLD --engine-hash NEW --reason REASON` performs that transition. `operator.py retry-job JOB --engine-hash NEW` retries only an eligible failed job with fewer than three attempts, preserving its counter and reacquiring the exact input hold. Authoring retries use the same bounded database operation.

## Diagnostics and privacy

Decoder failures preserve stage, tool/version, command recipe, exit/signal, timing and at most 2 KiB of sanitized stderr. Public error codes remain stable. URLs, credentials, absolute paths and terminal controls are stripped. The complete database diagnostic is bounded to 4 KiB. Old payloads remain valid; terminal errors merge with existing numeric metrics.

Child inference errors retain structured diagnostics across IPC and the authenticated BFF route. Reporting failure logs only the sanitized record. Failed analyses retain measured timings and available resource samples; unavailable values are omitted or null. Memory availability from psutil describes the observed host and must not be mistaken for the container's configured 8 GiB allowance.

## Validation and acceptance boundaries

Run:

```sh
# Separate package
PYTHONPATH=src python -m pytest -q tests

# SplitIn
PYTHONPATH=services/bff services/bff/.venv/bin/python -m pytest -q services/bff/tests/test_listing_chapters.py services/bff/tests/test_listing_video_revisions.py services/bff/tests/test_listing_caption_delivery.py
node scripts/listing-video/test-database.mjs --semantic-chapters --generate-types
npx tsc --noEmit -p tsconfig.listing-video-pipeline.json
```

The database harness runs actual independent sessions for hold-before-cleanup and cleanup-before-hold. Synthetic dense refinement, rotation/VFR, early generator cancellation, structured child errors, redaction, timeout and bounded stderr have executable regressions.

Only listing-01 and listing-02 are admitted. The second retry must wait for the first result, terminal hold release and cleanup. Automatic publication stays disabled. Empty chapter output is successful processing with abstention, not proof of room recognition. The other 30 listings and model-quality qualification remain gated.

## Billing and rollback

Reservations, estimated usage and provider-reported charges are distinct. `reserve_listing_chapter_operator_run` records diagnostic reservations atomically; reconciliation requires a finished operation and a provider billing reference. Unknown charges stay reserved. Modal's hourly app/resource report does not directly establish per-call charges: any per-video allocation must state its method.

Rollback: pause policy admission and automatic publication; drain or explicitly cancel active attempts and retain their evidence/reservations. Deploy the previous package/image and use the guarded rollout operation to restore its matching hash. Keep additive schema changes. No listing media rollback is required.


## Verified pilot outcome

Both jobs are `ready` on attempt 2. Original failed attempts remain unchanged. Both results are explicit abstentions (zero confident chapter markers), stored privately.

| Video | Frames analyzed | Processing wall time | Requested-resource processing estimate |
|---|---:|---:|---:|
| listing-01 | 456 | 399.26 seconds | $0.02808 |
| listing-02 | 439 | 514.44 seconds | $0.03618 |

Peak sampled inference RSS was approximately 5.23 GiB and 5.21 GiB. No compute increase was needed. Both terminal holds are released; cleanup timestamps are recorded. Worker shutdown messages were observed at 16:03:47 and 16:17:23 UTC, and the final container listing was empty. No chapter revisions were published. Admission is paused for review with only the two original revisions on the allowlist. The dispatcher schedule remains unchanged.

### Cost evidence

- Internal reservations: **$10**, comprising four $2 attempts and one $2 diagnostic/qualification reservation. Limit: **$50**. These reservations are not charges.
- Successful-processing estimate: **$0.06426** total, plus about **$0.00264** for measured model startup. This excludes other container initialization, idle lifetime and repair/dispatcher overhead.
- Provider-reported worker and diagnostic charges to date: **$0.15904802**. These include original failed attempts, retries, model/container lifetime and worker checks in their app buckets.
- Shared dispatcher charges in the 13:00 UTC onward pilot window: **$0.05309291**. Charging that entire hourly window to this pilot gives **$0.21214093** of observed app/resource charges. This is an explicitly allocated window total, not an exact per-video bill.
- Full-day dispatcher charges in the snapshot: **$0.25852784**; pre-pilot hours are excluded from the window allocation above.
- Provider hourly buckets can still receive delayed usage. No final per-attempt charges were written and no reservations were released. Persistent-volume overhead has no separately attributable charge in this report and is not assumed to be free.
- Five-minute normalization of processing-only estimates: **$0.108**. This is above the $0.10 target and excludes startup/overhead; two short videos do not establish five-minute qualification.

Rates were retrieved from the authenticated Modal rates API: $0.04730 per physical CPU core-hour and $0.00800 per GiB-hour, on 2026-10-01. Estimation uses four requested cores and 8 GiB. Actual billing uses the higher of requested and measured resources, so wall-clock estimates are distinct from provider charges. See [Modal pricing](https://modal.com/pricing).

### Release identities

- BFF: `74926149-673c-4bb6-859b-904e13424f9e` (isolated release from deployed commit `7a3aa439808a16a2b92a0898568e432cebec5390` plus the two diagnostic runtime files).
- Worker image: `im-Nuypyqs3NnDAiXCti8fJae`.
- Engine: `25436d2976519b47983f33c3690f89214b412091ec147d8b8dcfb1d83f2a8e27`.
- Rollback engine/image: `09e4b05bac48a11895816596e57ed1aca8d0171b174d4c843a8f0df16a847439` / `im-WjojJIvtQEl7JltSSeHhAd`.

Source files remain uncommitted. Runtime deployment does not publish the package or persist Git changes. Machine-readable evidence: `evidence/decoder-repair-pilot-2026-10-01.json` and `evidence/decoder-repair-cost-2026-10-01.json`.
