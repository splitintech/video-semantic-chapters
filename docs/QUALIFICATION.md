# Qualification protocol

Freeze the dataset split, recipe hash, weight manifest and thresholds before the held-out run. At least 30 held-out properties, 200 eligible visits, 30 evaluated and published predictions per enabled category, second review on all ambiguous boundaries and at least 20% of annotations. Public auto-publication requires 95% label precision, 90% starts within two seconds, and 70% eligible-visit coverage. Report property-cluster bootstrap intervals, failures and abstentions. Categories without evidence remain review-only.

Compare SigLIP2 and Places365, each alone and with Grounding DINO. Evaluate optional DINOv2 revisit evidence separately; it is not a ready-made room classifier. Room numbering is human-approved initially. Select a passing recipe using total billed cost including cold starts and failures, then model count within a 10% cost band and latency. Cost target: $0.10/five-minute video. Performance: p95 <=3600 seconds from playback readiness, 100 videos/day, burst of 20. The current repository contains no fabricated passing report.

Run identical inputs and recipe on Modal and Daytona. Record image digest, SDK version, provider region/resources, execution IDs, reserved/actual cost, cold/warm timing, output differences, retries and cancellation. Include malformed media, network interruptions, lost dispatch responses, expired leases, process kills and provider switches. Do not equate a fake SDK test with a deployed qualification.

Application qualification separately covers Chromium/Firefox/WebKit, actual desktop Safari, physical iPhone Safari and Android Chrome. Verify fullscreen-only navigation, native fallback without custom markers, captions, seek continuity, actor isolation and zero protected-original viewer requests. Keep unavailable checks pending.

The broader rights-cleared annotated dataset, provider accounts, physical devices and seven-day pilot are external release prerequisites. Software tests cannot satisfy those prerequisites.

## Executable comparisons and release evidence

Prepare a complete local Places365 mapping with `scripts/prepare-places365.py` using the official category index, trusted weights, and immutable upstream commit. Review its mapping and license before benchmarking. Run `scripts/benchmark-matrix.py --recipes-only` with the SigLIP2, Places365 and Grounding DINO locks to get the four recipe hashes before freezing per-category score thresholds. Then run the matrix against the frozen manifest. The four recipe runs share one held-out workload hash; model startup failures and failed inputs are retained. An optional `--embeddings` DINOv2 lock adds four paired runs under `revisit/`. With reviewed `physicalRoomId` annotations, use `evaluate --revisit` for both sides to report same-room precision, recall and abstentions separately. Keep room numbering human-approved.

The analysis records sampled peak process memory, sampled workspace bytes, and GPU memory where `nvidia-smi` is available. Missing GPU measurements remain null. Sampling is supporting evidence, not an operating-system hard resource limit. Evaluation reports include property-cluster uncertainty intervals, per-category intervals, boundary errors, and measured correction time.

`video-semantic-chapters qualification-report quality.json attempts.json --model-count N` combines quality with all reconciled provider attempts. Include failed attempts, cold starts and downloads in actual provider charges. Timestamps are epoch seconds; `readyAt` is playback readiness, not queue claim time. Missing billing prevents selection; a video with no successful completion cannot silently disappear from the turnaround gate. Region/image identity must be recorded per attempt. Run the same frozen workload on each provider and preserve separate reports.

### Provider attempt records

Supply one report per provider, region, image, SDK version and resource configuration. Use unique `attemptId` and `executionId` values, `inputId`, `checksum`, `outputRevision`, `durationMs`, the frozen `configHash`, and the original playback `readyAt` across retries. Each attempt records `submittedAt`, `finishedAt`, terminal `state`, `actualUsd`, a billing export reference in `billingRef`, `coldStart` and `cleanupConfirmed`. Record `imageDigest` as a full SHA-256 OCI digest and `resources` as an object. Use the same `burstId` for a burst of distinct inputs made ready within one second.

The report counts each video's earliest completion once. Failed attempts and duplicate completions still incur their recorded charges. A partial bill has a known subtotal and leaves the final cost empty. Deployment identity changes require separate reports. Missing evidence leaves the corresponding provider gate open.

For provider selection, pass both reports to `video-semantic-chapters benchmark reports.json`. Each must match the held-out input IDs, immutable revisions, durations and checksums in the quality report. The reports must each cover cold and warm work, recovery from a failed attempt, cleanup, a completed burst of at least 20 and 100 distinct videos made ready and finished within a rolling 24-hour window. The existing quality, cost and turnaround thresholds then determine which measured candidates qualify.

No report in this package claims current model quality, real-device acceptance, provider qualification, or production backfill completion.
