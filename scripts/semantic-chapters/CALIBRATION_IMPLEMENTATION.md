# Room decision calibration implementation — 2026-10-01

## Delivery status

| Recommended step | Status |
|---|---|
| Calibrate per-room score and margin rules | Implemented; reproducible private development candidate produced |
| Evaluate temporal smoothing | Implemented and tested; 0/800/1600 ms compared; selected candidate uses no smoothing |
| Measure errors on independent properties | Evaluation tooling implemented; independent human annotations still pending |
| Consider object evidence/fine-tuning if needed | Decision deferred until independent errors are measured; no new model or training started |

This is code delivery and local evaluation, not production qualification or deployment.

## What changed

The standalone package now supports:

- An optional versioned per-category decision policy in `Recipe`. Missing/unsupported categories abstain. Legacy recipe identities and behavior remain unchanged.
- Elapsed-time smoothing with temporal majority support, explicit unknown barriers, bounded gap handling and missing-tail abstention. The existing minimum chapter duration remains intact.
- Optional private, image-free observation export from `analyze --observations`, excluding embeddings.
- `calibrate`, `evaluate-calibration` and `replay-decisions` CLI commands.
- Source-engine and inference-recipe provenance; property/checksum split isolation; explicit ambiguous labels; missing-prediction accounting; confusion and error reports.
- Synthetic example data, a JSON schema, authoring instructions, and regression coverage.

The BFF generated contract was synchronized. No viewer response fields or database tables changed; the existing result JSON schema remains identical. No frontend changes or database migration are required for this code delivery.

## Reproduce the SplitIn development experiment

From the SplitIn checkout, using an environment with the standalone package's dependencies:

```sh
PYTHONPATH=../video-semantic-chapters/src python scripts/semantic-chapters/calibrate-pilot.py \
  --output /tmp/chapter-calibration-review
```

Choose a new output directory on each run. The script accepts only listing-01 and listing-02, checks source-engine and recipe consistency, and reconstructs the development dataset from the previously recorded 895 observations and 90 visual reviews. It makes no provider calls, database writes, storage writes or publication requests. It preserves the original assistant-review attribution and never claims human approval.

The default support profile requires three properties and ten accepted samples per enabled category. With only two pilot properties, it correctly enables no categories. A separately labeled exploratory profile uses one property and three samples per category; it remains development-only and unqualified.

## Measured development result

| Measurement | Existing decision rules | Exploratory candidate |
|---|---:|---:|
| Clear reviewed samples | 58 | 58 |
| Accepted correct sampled predictions | 1 | 39 |
| Accepted incorrect sampled predictions | 0 | 0 |
| Abstained sampled predictions | 57 | 19 |
| Private cached chapter suggestions | 0 | 8 |

The 32 ambiguous/transition views remain visible in the dataset and are not converted to invented labels. These are assistant-reviewed development samples. **39/39 accepted correct samples is fitting performance, not independently measured accuracy.**

The selected candidate enables Living room, Kitchen, Bedroom, Bathroom, Laundry and Hallway as development classifications. Hallway still never becomes a navigation chapter. Closet, Office and other unsupported/conflicting categories abstain. Smoothing at 800/1600 ms produced 36/35 correct accepted samples versus 39 at 0 ms; the selector therefore kept 0 ms. Smoothing remains available and tested without being forced into this candidate.

Candidate private suggestions (local JSON only):

| Video | Area | Start–end |
|---|---|---|
| listing-01 | Bedroom | 55.6–64.2 s |
| listing-01 | Bedroom | 69.6–73.6 s |
| listing-01 | Bathroom | 82.8–85.8 s |
| listing-01 | Bathroom | 86.0–91.267 s |
| listing-02 | Kitchen | 15.0–18.6 s |
| listing-02 | Bathroom | 23.8–31.633 s |
| listing-02 | Laundry | 43.0–46.4 s |
| listing-02 | Bedroom | 47.6–52.0 s |

Multiple bedroom/bathroom visits are not assertions of multiple physical rooms. Some boundaries remain fragmented. These suggestions require video review; they were not inserted into listing chapter records or made visible to viewers.

## Property-separated diagnostic

The script also fits on one pilot and evaluates on the other, without using that other video's labels for fitting:

- Fit on listing-02, evaluate listing-01: 15 correct / 18 accepted samples (83.3% precision), 15/28 clear samples covered.
- Fit on listing-01, evaluate listing-02: 6 correct / 6 accepted samples, only 6/30 clear samples covered.

Both videos already influenced implementation, and their labels are assistant reviews. This is a development crosscheck, not an untouched qualification set. It demonstrates that the fitted candidate cannot be assumed to generalize. Neither direction establishes the agreed precision/coverage gates.

## Remaining data and release gates

Provide authorized independent properties with human-reviewed room intervals and acceptable boundary ranges. Use the standalone `docs/CALIBRATION.md` workflow to collect revision-bound score caches, then run held-out frame evaluation and the existing full-visit qualification pipeline. Current `held-out-status.json` explicitly reports `pending_independent_annotations`.

Retain the existing 30-property/200-visit, per-category, second-review, precision, boundary, coverage, cost and turnaround requirements. If a frozen candidate fails on independent data, benchmark prompt/object evidence alternatives before deciding on separately authorized model training. Do not reuse that evaluated set as an untouched test after tuning against it.

## Validation

- 80 standalone-package tests passed, including 23 new calibration tests and real FFmpeg coverage.
- 2 SplitIn pilot-runner tests passed.
- 32 BFF chapter/revision/caption tests passed.
- Generated Python contract drift check passed.
- Existing viewer `AnalysisResult` JSON schema is unchanged.

## Release and rollback boundary

Source engine identity: `f9ae01556908037d9d90224e7e677293c1fdea51be9bf0614f7f3b47f44e365a`.
Exploratory recipe identity: `0a9698495fc852916026ee6c88f6cc7a5a866fc072c93ede524f8b4f0865d370`.

The local Modal build manifest now attests the new source, but no deployment occurred. Production remains on its prior engine/recipe. Admission and publication were not modified; the remaining 30 remain disabled. No cloud inference was required, so this implementation added no provider inference spend.

Future rollout must use the existing paused-admission, matching-engine deployment procedure and a separate private recipe identity. Do not overwrite historical results or install this development candidate as a qualified publication policy. The default model/recipe is unchanged, and no video files were modified. These files are not committed or pushed by this task.

## Files

See `CALIBRATION_FILES.txt`; paths are grouped by repository and exclude unrelated edits and the earlier decoder repair.
