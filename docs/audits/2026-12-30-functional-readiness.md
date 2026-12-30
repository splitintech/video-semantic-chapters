# video-semantic-chapters functional readiness audit

30 December 2026 · Reviewed `main` at [91c8c5c365](https://github.com/splitintech/video-semantic-chapters/commit/91c8c5c3658f188ef5dfb0e90801d4e701e376ab).

**The chaptering pipeline passes local tests. Accuracy and hosted provider qualification remain open.**

The Python engine analyses a walkthrough, proposes time-bounded labels, produces revision-aware artifacts and supports provider dispatch. A local result and a model’s output do not on their own establish a production publication decision.

## User workflows and backend coverage

| Workflow | Evidence at this revision | Remaining boundary |
| --- | --- | --- |
| Produce chapter artifacts | Engine, artifact, calibration and measurement tests passed on synthetic inputs. The code separates model predictions, review and revision-aware publication. | Check chapter boundaries and labels against independently annotated, held-out properties before enabling automatic publication. |
| Operate a worker | The repository includes provider, job and supervision contracts. Its qualification guide requires paired Modal/Daytona measurements. | Measure real success rate, cold starts, cost, retries and end-to-end latency on the same frozen input set and model recipe. |

## Verification record

| Check | Entry point | Observed result |
| --- | --- | --- |
| pipeline | `python -m pytest -q tests/test_engine.py tests/test_artifacts.py tests/test_calibration.py tests/test_measurement.py` | Passed · 45 passed |

GitHub reported **success** on the reviewed commit.

- [test](https://github.com/splitintech/video-semantic-chapters/actions/runs/52282430515/job/161685748334) — success.

## Distribution and hosted evidence

GitHub listed no published release for this repository at the time of review. The source revision is identified above.

| Exact package checked | Registry response |
| --- | --- |
| [video-semantic-chapters@0.2.0](https://pypi.org/pypi/video-semantic-chapters/0.2.0/json) | HTTP 404 · version unavailable from the public registry |

The [public engineering page](https://www.splitin.net/engineering/open-internal-tools/video-semantic-chapters) returned HTTP 200 with Vercel’s `react-request-ssr` response header and a heading in the original HTML. This checks the product page. The workflow results above describe the executable itself.

## Acceptance still open

Build the held-out evaluation set and document precision, timing, coverage and provider economics against the thresholds in the qualification guide.

## Reviewed source

- [src/video_semantic_chapters/engine.py](https://github.com/splitintech/video-semantic-chapters/blob/91c8c5c3658f188ef5dfb0e90801d4e701e376ab/src/video_semantic_chapters/engine.py)
- [src/video_semantic_chapters/providers.py](https://github.com/splitintech/video-semantic-chapters/blob/91c8c5c3658f188ef5dfb0e90801d4e701e376ab/src/video_semantic_chapters/providers.py)
- [docs/QUALIFICATION.md](https://github.com/splitintech/video-semantic-chapters/blob/91c8c5c3658f188ef5dfb0e90801d4e701e376ab/docs/QUALIFICATION.md)
- [docs/CALIBRATION.md](https://github.com/splitintech/video-semantic-chapters/blob/91c8c5c3658f188ef5dfb0e90801d4e701e376ab/docs/CALIBRATION.md)
- [docs/DEPLOYMENT.md](https://github.com/splitintech/video-semantic-chapters/blob/91c8c5c3658f188ef5dfb0e90801d4e701e376ab/docs/DEPLOYMENT.md)
