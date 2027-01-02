# video-semantic-chapters implementation and acceptance plan

30 December 2026 · Proposed work · [Functional readiness audit](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/docs/audits/2026-12-30-functional-readiness.md) · [Planning baseline](https://github.com/splitintech/video-semantic-chapters/commit/027f25f5617ab60c53db1d540fe0102f91556173).

**Starting point.** The chaptering pipeline passes local tests. Accuracy and hosted provider qualification remain open.

**Accountable roles.** Model/evaluation maintainer, annotation reviewers, provider operators and the embedding application's playback owner sign off their own evidence.

**Prepare before starting.** Prepare consented walkthroughs, independent annotators, pinned recipes/weights, disposable Modal and Daytona targets and an approved cost ceiling. Freeze thresholds before evaluating holdout data.

## Remaining audit items

| Audited workflow | Open work recorded in the audit | Steps |
| --- | --- | --- |
| Produce chapter artifacts | Check chapter boundaries and labels against independently annotated, held-out properties before enabling automatic publication. | 1, 2, 3, 5 |
| Operate a worker | Measure real success rate, cold starts, cost, retries and end-to-end latency on the same frozen input set and model recipe. | 3, 4, 5 |

The public version queries returned [video-semantic-chapters@0.2.0](https://pypi.org/pypi/video-semantic-chapters/0.2.0/json) (HTTP 404). The release steps below use those results as the starting point.

## Implementation sequence

### 1. Build an independent evaluation set

Split by property so training and held-out examples cannot overlap. Collect at least 30 held-out properties and 200 eligible visits. Obtain second review on all ambiguous boundaries and at least 20% of annotations. Record abstentions and ensure at least 30 evaluated and published predictions per enabled category.

**Acceptance.** The frozen dataset manifest, revision, reviewers, eligible counts and per-category coverage are sufficient to compute the repository’s qualification metrics.

### 2. Calibrate and choose a recipe

Compare the documented SigLIP2 and Places365 alternatives, with and without Grounding DINO, on equal inputs. Evaluate optional revisit evidence separately. Keep human-approved room numbering. Measure precision, boundary timing and eligible-visit coverage with property-cluster intervals.

**Acceptance.** Auto-publication is proposed only for categories reaching 95% label precision, 90% of starts within two seconds and 70% eligible-visit coverage. Other categories stay review-only.

### 3. Qualify the worker and artifact lifecycle

Pin image, model and input digests. Exercise original/updated video revisions, stale results, corrupt or unavailable media, worker loss, retries, cancellation and dispatch failover. Compare all accepted outputs against the requested revision and located artifacts.

**Acceptance.** The supervisor can identify every attempt and either publish exactly the allowed revision or abstain. Retries never replace a newer review or silently discard failed attempts.

### 4. Measure both real provider paths

Run the same frozen inputs on Modal and Daytona, including cold/warm starts, failed jobs and a burst of 20. Reconcile regional resource configuration, per-attempt results and actual billing. Compare to $0.10 per five-minute video, p95 at most 3,600 seconds from playback readiness and 100 videos per day.

**Acceptance.** Each candidate has a complete cost/latency/quality report with failure and cleanup evidence. A missing bill or inadequate sample leaves provider selection open.

### 5. Qualify the consuming viewer and distribution

Test desktop browser engines, desktop Safari, iPhone Safari and Android Chrome. Check fullscreen-only navigation, native fallback, captions, seek continuity, account isolation and protected-original request counts. Verify a clean install of the wheel/sdist or document source-only use.

**Acceptance.** Clients seek to the correct approved chapter and fetch zero protected originals as required by the protocol. The chosen recipe, provider and install channel can be reproduced from the release record.

## Implementation evidence · 1 January 2027

1. **Independent annotations.** The evaluator checks a primary reviewer per annotation and distinct second reviewers for at least 20% of all held-out annotations and every ambiguous boundary. Short, hidden and unrecognizable intervals count toward review coverage. The report exposes eligible, covered and unmatched visits for each category. Collect and approve the 30 rights-cleared held-out properties and 200 eligible visits before qualification.
2. **Recipe comparison.** The frozen manifest binds candidate recipe hashes to their category thresholds. The four SigLIP2/Places365 classifier and Grounding DINO combinations run on the same held-out revisions. Optional DINOv2 runs have separate outputs and a physical-room pair report with abstentions. Every enabled category must reach 95% precision, 90% starts within two seconds and 70% eligible-visit coverage. The regression fixtures verify the gates. Performance across the four actual recipes and any optional revisit gain still need reviewed data and pinned weights.
3. **Worker and artifacts.** All 91 Python tests passed with FFmpeg 9.0.1 and the pinned Modal 1.6.0 and Daytona 0.220.0 SDKs. The worker has two seconds for cooperative shutdown before the bounded terminate and kill steps. The worker reports completion only after the control plane explicitly accepts it. With pinned SigLIP2 weights, the real worker analyzed generated original and updated revisions and proposed zero chapters. The loopback HTTPS control plane accepted the update and returned null for a stale completion. The worker reported `completion_abstained`. The rehearsal also exercised unavailable and corrupt media, inference process loss, denied lease renewal and duplicate acquisition. The isolated PostgreSQL run passed 46 SQL files, including 13 chapter files, and both hold/cleanup race orders. The full mounted driver stopped in an earlier reseed fixture missing `profiles.host_type`, so the isolated run omitted the two reseed tests and used the chapter companion files where needed. Hosted revision acceptance and account-backed leases remain open.
4. **Providers.** The report gates correlate one frozen workload, image, resources and bill per deployment. They count first completion per input, all billed attempts, a completed burst of at least 20 and 100 distinct videos made ready and completed in a rolling 24-hour window. Paired Modal and Daytona runs on the same pinned recipe, reconciled bills and provider cleanup receipts remain open.
5. **Viewer and distribution.** The mounted SplitIn player passed eight fresh loopback checks each in Chromium 147 and WebKit 26.4. They include fullscreen chapter navigation, an in-place seek to two seconds, captions, playback continuity, zero protected-original requests, denied chapter metadata and simulated native fallback. The Firefox rerun encountered a local process launch and graphics failure. Desktop Safari 27.2 requires Remote Automation for a scripted run. Physical iPhone Safari and Android Chrome are still pending. The 0.2.0 wheel and sdist built successfully. Separate clean installs of the wheel and sdist each passed dependency checks and CLI help, schema, validation, freeze and evaluation. PyPI returned 404 for 0.2.0 and GitHub listed zero published releases. Build from source or install a locally built artifact until a release is published. [PyPI 0.2.0](https://pypi.org/pypi/video-semantic-chapters/0.2.0/json) · [GitHub releases](https://github.com/splitintech/video-semantic-chapters/releases).

## Verification

- Run the audited local pipeline checks. `python -m pytest -q tests/test_engine.py tests/test_artifacts.py tests/test_calibration.py tests/test_measurement.py`.
- Check provider and worker contracts before account-backed tests. `python -m pytest -q tests/test_providers.py tests/test_supervisor.py`.

## Recovery and handoff

Keep automatic publication disabled for any category or provider that misses its threshold. Revert to the previously approved recipe or human review, retain original media and review history, and reconcile outstanding compute before requeueing.

## Source and test references

- [src/video_semantic_chapters/engine.py](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/src/video_semantic_chapters/engine.py)
- [src/video_semantic_chapters/providers.py](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/src/video_semantic_chapters/providers.py)
- [docs/QUALIFICATION.md](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/docs/QUALIFICATION.md)
- [docs/CALIBRATION.md](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/docs/CALIBRATION.md)
- [docs/DEPLOYMENT.md](https://github.com/splitintech/video-semantic-chapters/blob/027f25f5617ab60c53db1d540fe0102f91556173/docs/DEPLOYMENT.md)
