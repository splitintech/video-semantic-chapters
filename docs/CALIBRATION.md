# Decision calibration and temporal evaluation

This workflow tunes **acceptance rules**, not model weights or probabilities. It
makes no network calls and never publishes chapters. SigLIP2's sigmoid scores
remain unchanged. See the [model documentation](https://huggingface.co/docs/transformers/model_doc/siglip2)
and the distinction between model scores and [calibrated probabilities](https://scikit-learn.org/stable/modules/calibration.html).

## 1. Collect authorized, revision-bound evidence

Use an approved local processed rendition, with the same verified checksum and
effective timeline used by playback:

```sh
video-semantic-chapters analyze processed.mp4 --request request.json \
  --output result.json --observations private-scores.json
```

`--observations` is optional. It exports timestamps and room scores, excluding
images, embeddings, credentials and local paths. It refuses to overwrite an
existing cache and sets file mode 0600. Delete private caches according to your
application's diagnostic retention policy (SplitIn: 30 days). No model API or
training permission is implied by evaluation authorization.

## 2. Review and partition data before tuning

See `examples/calibration-dataset.schema.json` and the wholly synthetic
`examples/calibration-dataset.json`. Each video declares its property, checksum,
playback revision, duration, explicit evaluation permission, observations, and
reviewed frame labels. Copy `sourceEngineHash` and `evidenceRecipeHash` from the score export. Never combine caches from different source engines into one dataset. The held-out reader rejects a source-engine mismatch.

- Label clear frames and mark ambiguous/transition frames explicitly.
- Record the actual reviewer and reviewer type. Assistant labels must not be
  relabeled as human reviews without a real review.
- Match label timestamps to observations exactly; missing predictions reduce
  coverage instead of being silently discarded.
- Assign entire properties to `development` or `test`. Duplicate inputs and
  properties crossing splits are rejected.
- Keep held-out properties separate from all prompt/model/threshold decisions.
- Also annotate complete area visits and acceptable start ranges using
  `docs/ANNOTATION.md`. Sparse frame labels cannot establish chapter boundaries,
  visit coverage or physical room identity.

## 3. Fit per-category rules on development data only

```sh
video-semantic-chapters calibrate dataset.json --recipe recipe.json \
  --output calibration.json
```

Defaults require at least 10 accepted samples from three properties per enabled
category, with at least 95% development precision. Unsupported or contradictory
categories remain disabled. These support defaults are not the production
qualification minimums. The fitter evaluates 0, 800 and 1600 ms smoothing windows,
selects the most correct accepted development samples, then precision, then the
smaller window. Each candidate and its error/confusion report is retained.

For a clearly labeled small development experiment only, support requirements
can be explicitly lowered with `--minimum-accepted 3 --minimum-properties 1`.
The output still says `development_only`, `qualified: false`, and
`automaticPublication: false`. Never treat fitting precision as held-out accuracy.

Extract `selected.recipe` from the report to a candidate recipe for replay or a
new private analysis. Every rule and smoothing parameter participates in recipe
identity. Old recipes retain their original hash when `decision` is absent.
Caches reject inference-recipe mismatches; changing models or prompts requires
fresh scores rather than replaying the old model's evidence.

## 4. Evaluate smoothing and chapter behavior

```sh
video-semantic-chapters replay-decisions dataset.json --recipe candidate.json \
  --output suggestions.json
```

The opt-in smoother uses elapsed-time weights so dense refinement frames cannot
outvote a longer coarse interval. It requires temporal majority support and
stops at explicit unknown views or missing-data gaps. It preserves timestamps,
embeddings used internally for identity suggestions, minimum visit duration,
and the existing persistence test. Missing tails become unknown. Brief known
label fluctuations can be smoothed; explicit unknowns are never bridged.

Inspect complete suggestions against footage: desk close-ups do not establish a
separate office, and a shoe rack does not establish a closet. Replay uses cached
sampling times; run the frozen candidate through fresh full analysis before any
release qualification because refinement requests may change.

## 5. Measure independent errors and qualify separately

```sh
video-semantic-chapters evaluate-calibration independent-dataset.json \
  calibration.json --output held-out-frames.json
```

The command rejects development property/checksum reuse and changed recipe
provenance. Missing/failed observations count against coverage. Without test rows
it reports `pending_independent_annotations`, not success. Frame evaluation never
returns production qualification, even with perfect scores.

For full release qualification, run the existing `benchmark` and `evaluate`
commands on frozen full-visit annotations and actual fresh results. The existing
30-property, 200-visit, per-category support, second-review, precision, boundary,
coverage, cost and turnaround gates still apply. Frame reports cannot be passed
as qualifying reports to SplitIn's publication command.

If errors persist on independent data, benchmark prompt alternatives and the
existing optional Grounding DINO object-evidence adapter before considering
fine-tuning. Any weight training requires separately authorized training data.
Do not adjust a frozen candidate using held-out feedback and continue calling
that same set held out; acquire a new untouched test set for the next round.

## Deployment

The default recipe is unchanged. Code changes update engine attestation, not
production state. Deploy BFF contract compatibility before a worker with the new
optional recipe fields; use the existing paused-admission engine rollout and
private qualification flow. A candidate is a new recipe identity, not a rewrite
of existing results. No schema migration or video re-encoding is required.
Do not enable publication or the remaining backfill because a local replay ran.
