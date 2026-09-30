# Evaluation data contract

Customer footage is never part of this repository. Private evaluation permission does not grant training rights. Store files and annotation manifests outside Git.

Each dataset `videos` row contains `id`, `propertyId`, `split` (`development` or `test`), SHA-256 `checksum`, `evaluationAuthorized: true`, `path` (local processed video), `outputRevision`, `durationMs`, and `areas`.

Each area has `areaType`, integer `startMs`/`endMs`, `boundaryRangeMs: [earliestAcceptable, latestAcceptable]`, `recognizable`, `ambiguous`, and optional `secondReviewer` identifier. Annotate stable presentation rather than a glimpse through a doorway. Include unknown/transitional footage; do not stretch room labels across it. Store known physical-room identity separately from the category. Group all clips of a property and duplicate footage in the same split.

Review all ambiguous starts and at least 20% of eligible visits independently. Freeze manifests and thresholds before held-out runs. No missing or failed prediction may be removed from the denominator. A published label must overlap its true area for at least half its interval and start within that area (allowing a 2-second boundary tolerance); this prevents long, inaccurate intervals from passing through incidental overlap.

Run `video-semantic-chapters benchmark --dataset private-dataset.json --recipe recipe.json --output private-results --device cpu`, then `video-semantic-chapters evaluate private-dataset.json private-results thresholds.json`. Reports bind to one recipe hash. Local timings do not establish cloud cost or queue performance.

## Frozen evaluation input

Each unique checksum appears once in the manifest. Repeated tours belonging to one property share its verified `propertyId`; duplicate footage must not acquire another property ID. Record `outputRevision`, `durationMs`, and a primary `reviewer` for each annotation. A `secondReviewer` counts only when present and different from the primary reviewer. Include `correctionSeconds` per video when measured; absence is reported as unmeasured.

Run `video-semantic-chapters freeze-dataset dataset.json --output frozen.json`. The portable hash excludes local file paths and includes annotations, property identities, input revisions, reviewer identities, and consent fields. Changing those fields invalidates the frozen hash. No quality qualification is possible from an unfrozen manifest. The existing 32-file inventory is not an annotated or qualified dataset.
