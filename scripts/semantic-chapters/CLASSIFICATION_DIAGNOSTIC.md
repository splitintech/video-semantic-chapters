# Two-video room classification diagnostic — 2026-10-01

## Conclusion

Both causes are present. The immediate cause of zero chapters is an overly restrictive, uncalibrated combination of score and margin gates for this model/prompt recipe. The classifier also makes real mistakes; removing the gates is not a safe production fix.

Keep the pinned model initially. Calibrate the decision rules and evaluate temporal aggregation before deciding whether model fine-tuning is necessary. No production rules, model weights, listing media, or chapter publication settings were changed by this diagnostic.

## Method and evidence boundary

- Read only the two previously approved processed 480p MP4s; byte counts and SHA-256 checksums match the production jobs. No originals were accessed.
- Ran the exact deployed image, engine, SigLIP2 revision, recipe, FFmpeg and 4-CPU/8-GiB profile. A temporary wrapper recorded predictions while leaving inference and segmentation unchanged.
- Captured 456 and 439 unique frame observations, including coarse and refinement passes. Both final interval arrays exactly match the previously stored production results.
- Visually inspected 90 sampled views before reading scores. Recorded 58 clear labels and explicitly retained 32 ambiguous/transition views. These are **assistant-reviewed diagnostic labels**, not independent human ground truth or model qualification. Contact-sheet timestamps are approximate; comparisons use the corresponding model observation at the indicated odd second.
- Replayed individual gate removals against the same cached observations. These experiments do not retune production or establish boundary accuracy. A newly configured recipe could request different refinement frames.

Image: `im-Nuypyqs3NnDAiXCti8fJae`.
Engine: `25436d2976519b47983f33c3690f89214b412091ec147d8b8dcfb1d83f2a8e27`.
Model: `google/siglip2-base-patch16-224`, revision `75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2`.

## 1. Most frame predictions never reach the temporal rules

| Measurement | listing-01 | listing-02 |
|---|---:|---:|
| Analyzed frames | 456 | 439 |
| Rejected by score below 0.55 | 456 | 434 |
| Rejected by margin below 0.10 (overlaps above) | 347 | 364 |
| Pass both score gates | 0 | 5 |
| Median top score | 0.0578 | 0.0271 |
| Raw top label agrees with clear visual sample | 20/28 | 24/30 |
| Correct sampled predictions rejected by score gates | 20 | 23 |
| Final chapters with current recipe | 0 | 0 |

Overall, 890/895 observations fail the score gate. The five passing observations in listing-02 are hallway predictions in runs shorter than the two-second persistence requirement. Hallway is also deliberately excluded from navigation chapters. Therefore no useful navigation marker survives.

The model uses sigmoid image/text matching scores. The implementation's sigmoid and 64-token padding follow the model's documented usage; this diagnosis does not establish an incorrect sigmoid computation. However, the current 0.55 cutoff has not been calibrated to correctness for these residential prompts. A score of 0.02 does not mean a measured 2% room-label accuracy. [Official SigLIP2 documentation](https://huggingface.co/docs/transformers/model_doc/siglip2)

### Concrete correct predictions that were rejected

| Video/time | Visible area / model top label | Top score | Lead over next label | Rejection |
|---|---|---:|---:|---|
| listing-01, 00:57 | Bedroom | 0.2715 | 0.2538 | Score |
| listing-01, 01:29 | Bathroom | 0.2009 | 0.1992 | Score |
| listing-02, 00:17 | Kitchen | 0.0197 | 0.0195 | Score and margin |
| listing-02, 00:27 | Bathroom | 0.2157 | 0.2154 | Score |
| listing-02, 00:45 | Laundry | 0.1145 | 0.1129 | Score |
| listing-02, 00:49 | Bedroom | 0.0350 | 0.0313 | Score and margin |

## 2. Gate-removal experiments isolate the problem

| Offline change, all other rules retained | listing-01 chapters | listing-02 chapters |
|---|---:|---:|
| Current rules | 0 | 0 |
| Remove only score threshold | 0 | 0 |
| Remove only margin threshold | 0 | 0 |
| Remove both score gates | 6 | 5 |
| Also remove two-second persistence | 6 | 5 |

With both score gates removed, listing-02 yields these plausible suggestions:

- Kitchen: 00:15–00:21.
- Bathroom: 00:23.8–00:31.8.
- Laundry: 00:43–00:46.4.
- Bedroom: 00:47.6–00:52.
- Closet: 00:52.6–00:58.233.

These are private diagnostic candidates, not approved chapter boundaries. This establishes useful information in the existing model output without retraining.

## 3. Classification and temporal limitations remain

The raw top label matched 44/58 clear reviewed samples (75.9% on this limited diagnostic sample). That is not a production accuracy estimate and does not satisfy the separate publication qualification gate.

Examples of problems:

- listing-01, 00:03: the entry with a shoe rack is called **Closet**, score 0.5060. Removing gates creates a false closet chapter at 00:02.4–00:05.4.
- listing-01, 00:17: the kitchen view ranks **Office** first, with Kitchen second.
- A desk close-up inside listing-01's bedroom becomes a separate **Office** chapter at 01:04.2–01:08 in the ungated replay. Object/visible-area classification does not establish a separate physical room.
- Dark closet views and nursery/partial-bedroom views in listing-02 sometimes rank **Unknown** first.
- The temporal implementation groups uninterrupted frame winners; it does not smooth scores across brief outliers. The living-area sequence in listing-01 fragments into short runs. Its longest raw living-room run is 2.8 seconds, below the required three-second chapter duration.

Some short visits are intentionally ineligible: listing-01's visible laundry run lasts 2.4 seconds in the raw replay. Keep the agreed three-second minimum; do not silently lower it to inflate coverage. Likewise, removing persistence alone does not increase chapter counts in this replay.

## Recommended next engineering experiment

1. Establish reviewed room/transition labels and acceptable boundary ranges, with separate development and held-out properties. Keep ambiguous scenes and failures in the evaluation record.
2. Retain the pinned model and benchmark calibrated per-category acceptance and rejection rules, together with prompt vocabulary alternatives. Do not choose thresholds from these two videos and call them production-ready; do not simply replace sigmoid with softmax to make numbers look larger.
3. Evaluate time-based score smoothing/hysteresis that tolerates brief classification flicker while preserving genuine unknown intervals and transitions. Avoid inventing separate rooms from a desk or shoe rack.
4. Compare optional object evidence if reviewed errors persist. Fine-tuning becomes justified only if calibrated rules, prompts, and temporal handling still fail on independent evaluation. Training needs separately authorized data; private evaluation consent is not training consent.
5. Keep automatic publication disabled until precision, coverage and boundary gates pass. Manual reviewed chapters remain an independent path to useful markers.

## Operational outcome and cost

Both diagnostic calls completed and their private outputs were validated. Modal preempted one execution and restarted its input; that interruption is recorded, not treated as a classification failure. The temporary app stopped, and the container listing showed no remaining diagnostic containers.

A $2 reservation was added within the existing $50 budget. Modal's app/resource billing snapshot reports **$0.10343980** for this diagnostic app, including available usage from the preempted execution. This is provisional provider-reported usage, not a final per-video bill. The reservation remains unreconciled while usage reporting settles. Total internal reservations are $12, not $12 of actual charges.

Temporary video copies and frame/contact-sheet files are deleted after review. The retained evidence is image-free: scores, timestamps, recipe/model identifiers, visual labels, replay results and billing metadata. No video objects were written or replaced. Admission remains paused, publication remains disabled, and the other 30 listings remain outside the pilot allowlist.

## Artifacts

- `scripts/semantic-chapters/CLASSIFICATION_DIAGNOSTIC.md`
- `scripts/semantic-chapters/evidence/classification-diagnostic-2026-10-01.json`

No application or standalone-package source code changes were required for this investigation.
