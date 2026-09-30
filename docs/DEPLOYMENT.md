# Deployment and operations

## Shared build

Build the same package version into CPU and CUDA-compatible images. Pin the base image digest, dependency versions, FFmpeg build, model commits and weight checksums in the release evidence. Use `docker build --build-arg BASE_IMAGE=<digest> -t <tag> .`, push to your registry and configure the resulting image digest. Do not put credentials or private footage in the image.

## Modal

Install `.[modal]`, authenticate with the provider CLI, set CHAPTER_IMAGE_DIGEST and CHAPTER_RELEASE, and create the `video-semantic-chapters` secret containing CHAPTER_CONTROL_ORIGIN and CHAPTER_DEVICE. Deploy `modal deploy deploy/modal_app.py`. Use the release-specific app name as CHAPTER_MODAL_APP. CPU is default; benchmark an explicitly configured GPU before enabling it. One job per container and four containers maximum. A container caches its current recipe; a changed recipe clears the cache.

## Daytona

Install `.[daytona]`, configure DAYTONA_API_KEY, and create a snapshot from the identical released image. Set CHAPTER_DAYTONA_SNAPSHOT. The image entrypoint must allow process execution; configure the snapshot with a persistent idle entrypoint when required by Daytona, then the adapter starts `video-semantic-chapters worker` as an asynchronous session command. Record CPU/memory/GPU and actual region in evidence. GPU sandboxes must not depend on persistent volumes. Use on-demand capacity for qualification.

## Dispatcher

Run once per minute under cron, systemd, a container supervisor or the application's scheduler:

```sh
EXECUTION_PROVIDER=modal video-semantic-chapters dispatch
```

Required: CHAPTER_CONTROL_URL (HTTPS internal route), CHAPTER_CONTROL_ORIGIN, CHAPTER_DISPATCH_TOKEN, and the selected provider's credentials. Only the dispatcher receives provider credentials. Inference receives an exact attempt capability; it cannot claim jobs, reconcile billing or access other videos. Cloud worker SDK credentials must never be passed into attempts.

The durable application ledger is authoritative. Dispatch reservations have ten minutes for cold startup; starting an attempt changes this to a 120-second renewable lease. Workers heartbeat every 20 seconds; attempts stop after 20 minutes. Lease loss cancels decode and prevents completion. Core inference is sequential; external supervision enforces the hard wall-clock limit even during a blocked inference operation.

## Switching providers and cleanup

Stop admission to the old dispatcher, drain or invalidate its attempts, then change EXECUTION_PROVIDER. Keep `dispatch --cleanup-only` running against the old provider until all exact execution IDs are reclaimed. Never cancel an execution using the other provider's adapter. Do not enable automatic cross-provider failover.

## Cost control

Reserve the worst-case cost of a full attempt, including cold start and transfers, before launch. The integration starts with a conservative $2 reservation and a $50 budget; adjust the reservation only from a documented provider/resource price calculation. Reconcile actual invoices through the authenticated `bill` operation. Unreconciled reservations are retained, including crashed attempts. Billing lag is not a guarantee of an instantaneous hard provider cap. Configure provider-native budget alerts as a second control.

## Alerting and rollback

Alert at 30-minute queue age, 45-minute turnaround, repeated lease loss, exhausted budget, or any stale-result rejection spike. Monitor errors, cost, frames, latency, disk/memory and orphan executions. Disable admission, auto-publication and display independently. Roll back chapter pointers/UI without changing videos. Preserve human revisions.

## Official references

- https://modal.com/docs/guide/lifecycle-functions
- https://modal.com/docs/guide/trigger-deployed-functions
- https://modal.com/docs/guide/retries
- https://modal.com/docs/guide/secrets
- https://www.daytona.io/docs/en/sandboxes/
- https://www.daytona.io/docs/en/process-code-execution/
- https://www.daytona.io/docs/en/volumes/

## Engineering closure: 0.2.0

Build with `scripts/build-release.py`; release inputs must specify digest-pinned CPU/GPU base images, Debian snapshot, exact FFmpeg version, recipe path, and the SHA-256 of `requirements-linux.lock`. The shared lock includes transitive dependencies and hashes. No default mutable production base is accepted. A running Docker daemon is required to qualify the builds. `scripts/release-artifacts.py` checks wheel/sdist contents and records hashes; it does not publish them.

Workers verify `CHAPTER_ENGINE_HASH` and register that identity on start. Install policies with the same package version used to build the worker. Modal preloads the pinned recipe in its initialization hook. The resident inference subprocess is forcibly stopped on lease loss/deadline, including blocked model loading. Daytona additionally wraps the worker with GNU `timeout` at 1,200 seconds, followed by a five-second kill grace. Image snapshots must contain coreutils.

Set `CHAPTER_DISPATCH_STATE` to a persistent SQLite file owned by the dispatcher. Provider launch acknowledgements are flushed to this journal before control-plane registration. Pending acknowledgements replay before admitting another launch. Daytona can recover a lost launch receipt using its attempt label. Modal executions self-register their function call ID when the method begins. If a Modal launch never reaches the method and its launch receipt is lost, the platform startup/execution bounds apply; retain the unresolved-attempt alert and budget reservation until provider billing/reconciliation establishes its outcome. Never mark an unknown remote execution physically deleted without evidence.

`monitor.py` exposes aggregate Prometheus text through the trusted dispatcher control endpoint. Configure the textfile exporter/scheduler and `deploy/alerts.yml` in the actual environment. The rules are supplied but not installed in any account. Budget reservations remain charged until reconciled billing. The $50 application ledger does not promise instantaneous provider billing enforcement.

Official references used for adapter behavior: https://modal.com/docs/guide/function-invocation-methods and https://www.daytona.io/docs/en/python-sdk/sync/process/ . A client-side SDK timeout is not a server-side process cancellation.

## Modal remote build (no local Docker daemon required)

The Modal deployment supports two paths: set `CHAPTER_IMAGE_DIGEST` to a released registry image, or omit it to build the shared Dockerfile remotely using `deploy/modal-release.json`. The checked-in remote-build manifest pins the amd64 Python base, Debian snapshot, FFmpeg version, dependency-lock hash and engine hash. Its CPU profile does not qualify GPU or Daytona execution.

Modal does not support variable COPY sources or global ARG expansion in FROM consistently with Docker. The shared Dockerfile copies the examples directory; the deployment module renders known pinned arguments into a temporary Dockerfile for Modal. It verifies dependency and engine hashes before submitting the build. No customer media or credentials are copied into the image.

From this repository root, using the authenticated Modal CLI:

```sh
modal deploy deploy/modal_app.py
python scripts/modal-health.py --app video-semantic-chapters-0-2-0
```

The authenticated health method loads the pinned model before returning engine/config identity and FFmpeg version. This starts billable CPU execution, but admits no customer-video jobs and does not establish model accuracy. Configure `video-semantic-chapters` in Modal secrets with `CHAPTER_CONTROL_ORIGIN` and `CHAPTER_DEVICE=cpu` first. Model downloads are checksum verified during startup; no Hugging Face inference endpoint is used.

Modal's image ID is not an OCI registry digest. A remotely built Modal image does not replace the separately required portable registry-image/Daytona qualification. Modal also ignores Dockerfile USER: do not claim this runtime executes as the Dockerfile's chapter user.

Run `CHAPTER_MODAL_IMAGE_ID=<Modal image ID> modal run scripts/modal-smoke.py --output smoke.json` for a six-second project-owned synthetic inference test. This checks decoding and real model execution, not residential labeling accuracy. It creates a temporary Modal app and does not access the SplitIn database.


## Scheduled Modal dispatcher (2026-09-30)

Deploy `modal deploy --strategy recreate deploy/modal_dispatcher.py`. The dispatcher uses the existing pinned Modal engine image, runs once per minute, and does not load inference models. Keep `max_containers=1` and recreate deployments to avoid overlapping SQLite writers. The dedicated `video-semantic-chapters-dispatch-state` Volume persists receipt acknowledgements; the adapter closes SQLite before committing each change. Never delete this volume while executions or unacknowledged receipts exist.

Create the `video-semantic-chapters-dispatcher` secret with CHAPTER_CONTROL_URL, CHAPTER_CONTROL_ORIGIN, CHAPTER_DISPATCH_TOKEN, CHAPTER_MODAL_APP and CHAPTER_PRIVATE_PILOT=true. Keep the dispatch token identical to the trusted control service, never in source or inference attempts. For SplitIn, use its direct HTTPS Railway BFF origin for server-to-server requests; Cloudflare challenges on the custom domain reject Modal traffic. Configure the inference secret and BFF CHAPTER_CONTROL_ORIGIN to the same origin.

The control service must report scopeEnforced=true. In private-pilot mode the dispatcher refuses broad admission or automatic-publication policies. Persist the exact approved output-revision allowlist before enabling a recipe. An empty allowlist intentionally admits nothing, including reconciliation. The SplitIn integration migration is 20260930160000_listing_chapter_dispatch_scope.sql.

Verify `modal.Function.from_name('video-semantic-chapters-dispatcher-0-2-0', 'dispatch').remote()` and scheduled logs. Idle success proves control connectivity, not inference, dataset qualification or billing reconciliation. To stop scheduling, remove the schedule and redeploy, retaining the receipt volume and database state.


### Inference lifecycle cleanup

The Modal worker registers an exit hook to close every resident inference process. Startup registers each process before warming it so failed initialization also cleans up. Shutdown requests an idle exit, allows one second, then terminates for one second and force-kills with a two-second join deadline. Repeated cleanup is safe. Cleanup errors remain visible rather than reporting a successful shutdown.

Release verification must include health success followed by container scale-down and `chapter_worker_shutdown_complete` in logs, with no runner shutdown timeout. A health result alone does not test cleanup. Changes to the supervisor require regenerating the engine hash in `deploy/modal-release.json` and using that new attestation for future admission policies.
