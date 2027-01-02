# Evaluation data contract

Customer footage is never part of this repository. Private evaluation permission does not grant training rights. Store files and annotation manifests outside Git.

Each dataset `videos` row contains `id`, `propertyId`, `split` (`development` or `test`), SHA-256 `checksum`, `evaluationAuthorized: true`, `path` (local processed video), `outputRevision`, `durationMs`, and `areas`.

Each area has `areaType`, integer `startMs`/`endMs`, `boundaryRangeMs: [earliestAcceptable, latestAcceptable]`, `recognizable`, `ambiguous`, a `reviewer` identifier and an optional `secondReviewer`. Annotate when a view becomes stable. Include unknown and transitional footage. Record the same `physicalRoomId` for visits to the same verified room within a video when evaluating revisit evidence. Group all clips of a property in one split.

Review all ambiguous starts and at least 20% of all held-out annotations independently, including short, unrecognizable, hallway and unknown intervals. The evaluator counts a marked ambiguity or a start range with distinct endpoints as ambiguous. Eligibility for precision and coverage is assessed separately. Missing and failed predictions remain in the eligible denominator. A published label must overlap its true area for at least half its interval and start within that area, allowing a two-second boundary tolerance.

Run `video-semantic-chapters benchmark --dataset frozen.json --recipe recipe.json --output private-results --device cpu`, then `video-semantic-chapters evaluate frozen.json private-results thresholds.json`. Use the per-category thresholds for that recipe from the frozen manifest. Reports bind to one recipe and their held-out workload. Actual provider cost and queue performance are measured separately.

## Frozen evaluation input

Each unique checksum appears once in the manifest. Repeated tours belonging to one property share its verified `propertyId`; duplicate footage must not acquire another property ID. Record `outputRevision`, `durationMs`, and a primary `reviewer` for each annotation. A `secondReviewer` counts only when present and different from the primary reviewer. Include `correctionSeconds` per video when measured; absence is reported as unmeasured.

Run `video-semantic-chapters freeze-dataset dataset.json --thresholds-by-recipe policies.json --output frozen.json` before any held-out run. `policies.json` maps each candidate recipe hash to a category-to-minimum-score JSON object, for example `{ "<recipe SHA-256>": { "kitchen": 0.8 } }`. Use values chosen on development data. The portable hash includes these thresholds, annotations, properties, input revisions, reviewers and consent. It excludes local file paths. Record the frozen hash and approval time in the private evaluation record before starting, and keep the original frozen manifest with the results. The evaluator checks content identity and the externally recorded approval establishes when the values were chosen.
