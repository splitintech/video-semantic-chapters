# video-semantic-chapters

**Turn a continuous property walkthrough into suggested room chapters for an editor to review.**

![Local command list for analysis, validation, evaluation, benchmarking and worker operations](docs/screenshots/overview.png)

*Rendered help output. Listing commands does not load a model or analyze a property.*

[Install](#install) · [Input and output contracts](#contracts) · [Evaluation](#evaluation) · [Model licensing](#licensing)

## Review a first walkthrough

A property team can use candidate timestamps to check a long recording, compare results across processing recipes or prepare a navigation list for an editor. Start with a clip you are authorized to process and keep review separate from publication.

1. Install the local dependencies, then run `video-semantic-chapters --help`. Confirm that both FFmpeg and ffprobe are available before analyzing a file.
2. Copy [the request template](examples/request.template.json) into a private working directory. Use the actual file identity, checksum, duration and model locks for that clip.
3. Run the analysis and validation commands below. Compare proposed boundaries against playback. Inspect doorways, repeated rooms and quick camera turns where a suggestion may need correction.
4. Keep the reviewed result with the input revision. For a batch, evaluate against labeled examples before applying a recipe to other properties.

If validation fails, check that the request still matches the original file. Re-encoding a video changes its bytes and can also change its timing. A valid result describes the structure of the output. Room recognition still needs evaluation.

### Processing options

Local, asynchronous room chapter suggestions for continuous residential walkthroughs.
Python API, CLI and optional Modal/Daytona execution adapters. No hosted AI API is used.

**Release candidate: models and cloud deployments are not yet qualified.** Synthetic tests prove software behavior, not room-recognition accuracy. Automatic publication belongs to a separately qualified application policy.

## Install from source

Python 3.10+ and FFmpeg/ffprobe on PATH:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e '.[vision,test]'
pytest
video-semantic-chapters --help
```

For a local wheel or source distribution, install `.[build]` and run `python scripts/release-artifacts.py --output fresh-release`. Install either generated file with `python -m pip install /path/to/artifact`. Install the `vision` extra for inference. Version 0.2.0 is available from source.

Run one file:

```sh
video-semantic-chapters analyze walkthrough.mp4 --request private-data/request.json --output artifacts/result.json
video-semantic-chapters validate artifacts/result.json
```

`request.json` contains inputId, outputRevision, checksum (SHA-256), durationMs, and recipe. Generate model locks with `python scripts/lock-model.py google/siglip2-base-patch16-224 --revision main --kind siglip2 --output private-data/siglip.json`; this downloads weights locally and records the immutable commit and every required file checksum. Put that spec in `recipe.models`. Model assets must be reviewed and pinned before release; the lock command resolves `main` once, and runtime manifests contain only immutable commits. Never substitute a floating reference in a runtime manifest.

`examples/request.template.json` deliberately contains no pretend model hashes. Fill its models using the lock command before analysis. Tests generate their own synthetic video with a deterministic fake evidence adapter; these are not model benchmarks.

## Contracts

The core accepts a local file, `AnalysisRequest`, and `ModelAdapter`, then returns `AnalysisResult`. Milliseconds refer to the analyzed playback timeline. Observed intervals cover the whole timeline, including unknowns. Chapter candidates are separate navigation items. Identity suggestions do not establish legal room counts or verified property facts.

The runtime speaks a scoped control-plane protocol; `JobStore`, `ArtifactStore`, and `ExecutionProvider` are replaceable interfaces. SplitIn database/auth code is not part of the engine. The API does not need Supabase or a cloud account for local analysis.

## Evaluation

```sh
video-semantic-chapters freeze-dataset private-data/dataset.json --thresholds-by-recipe private-data/policies.json --output private-data/frozen.json
video-semantic-chapters evaluate private-data/frozen.json artifacts/predictions private-data/thresholds.json
video-semantic-chapters benchmark artifacts/recipe-reports.json
```

Group all clips of a property in one split. Use development data to choose recipe score thresholds and freeze those values before running the held-out test data. Missing predictions remain failures. See [the annotation contract](docs/ANNOTATION.md) and [the qualification guide](docs/QUALIFICATION.md).

## Licensing

Project-owned code: Apache-2.0. Model weights, FFmpeg builds and sample data have separate terms. No customer footage or training dataset is distributed. See `MODEL_NOTICES.md`.

## Decision calibration

Use the [calibration workflow](docs/CALIBRATION.md) to collect private frame scores, fit per-room acceptance rules, evaluate opt-in temporal smoothing, and measure property-separated errors. Development reports never authorize automatic publication. Existing recipes and their identities remain compatible.
