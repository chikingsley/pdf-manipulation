# Milestone 6: hosted service checkpoint

Date: 2026-07-20\
Status: historical implementation checkpoint; Cloudflare Container target rejected after this run

## Outcome

The hosted path is implemented far enough to build, validate, and run the real Linux image; qualification as a Cloudflare service awaits a private deployment. The production Vite build emits one Worker with static assets, Cloudflare Access authentication, D1 control state, R2 artifacts, rate limits, a Workflow job coordinator, and a per-actor Linux Container. The same Linux image completed a real digital text edit and offline PP-OCRv6 searchable-PDF job with its network disabled.

The remaining block is specific and external to the PDF engine. Wrangler's local Container monitor times out before starting either the real image or a 68-byte BusyBox HTTP image. The static Worker and `/api/health` route remain healthy, while the first request that resolves the Container Durable Object fails after approximately 21.4 seconds. A private Cloudflare deployment is required to determine whether this is only a local workerd/Wrangler defect and to collect real platform latency, memory, throughput, and cost.

Milestone 6 therefore remains open. This checkpoint separates physically proved behavior, implementation awaiting remote exercise, and missing work.

Subsequent architecture decision: Cloudflare Containers are excluded. The image and service results below remain valid Linux-engine evidence, while hosted dispatch moves to Cloudflare Queues with external HTTP pull consumers. The static application remains a Worker asset deployment rather than Cloudflare Pages.

## Hosted architecture implemented

- The frontend remains usable without an account or upload. Browser execution is the default; selecting hosted Linux still requires explicit consent before remote bytes can leave the device.
- The Worker verifies Cloudflare Access JWT issuer, audience, signature, and stable subject. Development authentication is accepted only on loopback.
- D1 stores owner-scoped document, asset, job, multipart-upload, quota, hash, revision, and expiry metadata. Workflow state contains metadata only; R2 and the Linux Container carry PDF and asset bytes.
- R2 keys are owner-scoped. Uploads require exact byte counts and SHA-256 values; direct PDF upload is capped at 96 MiB, multipart PDF upload at 256 MiB, and operation assets at 64 MiB.
- R2 supplies encrypted-at-rest object storage. The application applies a one-hour default retention window, a 15-minute maximum signed-artifact window, explicit deletion, multipart abort, and scheduled expiry cleanup. Remote bucket exercise remains pending. See Cloudflare's [R2 data-security behavior](https://developers.cloudflare.com/r2/reference/data-security/).
- The Workflow persists public job state in D1, polls the Linux engine in durable steps, archives successful output before publishing success, and restores source/current bytes and referenced assets after a Container restart. The public hosted job ID remains stable when a recovered Linux job receives a new internal ID.
- API and job rate-limit bindings, daily byte/job quotas, request-size limits, PDF-header checks, content hashes, filename normalization, and Linux PDF object/decompression limits reject unsafe or excessive inputs before expensive processing.
- The Container is non-root, receives no outbound network, bakes exact locked English and Persian PP-OCRv6 models into the image, runs one job worker and one OCR page worker, and exposes the same `0.8.0` service contract as local Linux.
- The emitted deployment package is now validated before every dry run. The validator fails unless the Container, Durable Object, D1, R2, Workflow, rate-limit, static-asset, and signing-secret declarations are all present.

The platform pieces follow Cloudflare's documented [static asset and Worker routing](https://developers.cloudflare.com/workers/static-assets/), [Access JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/), [Workflow durability rules](https://developers.cloudflare.com/workflows/build/rules-of-workflows/), and [Container architecture](https://developers.cloudflare.com/containers/platform-details/architecture/).

## Physical Linux Container proof

The exact image selected by the emitted Wrangler configuration was started from a fresh Container with Docker network mode `none`. The service responded in 906 ms; Docker's five-second health cadence marked it healthy at 5,257 ms. `docker image inspect` reported 668,062,669 bytes. The process used approximately 112 MiB before OCR and 480 MiB after the OCR run; container network I/O remained `0 B / 0 B`.

### Digital text edit

The hosted HTTP adapter loaded the controlled digital PDF with deterministic document and content hashes, changed `CLEARSCAN EDIT TEST 2026` to `CLEARSCAN EDIT TEST 2031`, and returned a real PDF rather than an overlay preview.

![Linux Container before and after](../../../runs/milestone-6/linux-container-proof/before-after.png)

| Measurement          |                                                             Result |
| -------------------- | -----------------------------------------------------------------: |
| Engine duration      |                                                          175.93 ms |
| Reported peak memory |                                                  187,609,088 bytes |
| Output size          |                                                        1,006 bytes |
| Output SHA-256       | `caf8c1192fe844e64a366f44b1c626efde7b53ad9831f457108b8d406d8ed0e9` |
| Independent readers  |                            PyMuPDF, pikepdf, PDFium, QPDF, Poppler |

All five readers reopened the output. PDFium and Poppler extracted the changed text, QPDF reported no syntax or stream-encoding errors, and a fresh local SHA-256 verification matched the job manifest.

### Offline scan OCR

The same fresh network-disabled image loaded the controlled image-only PDF and ran `ocr.searchable-pdf.create` using the baked PP-OCRv6 detector and recognizer through OpenVINO.

| Measurement          |                                                             Result |
| -------------------- | -----------------------------------------------------------------: |
| End-to-end wall time |                                                            3.550 s |
| Engine duration      |                                                            3.231 s |
| OCR inference stages |                                                            1.392 s |
| Reported peak memory |                                                1,456,369,664 bytes |
| Inserted word boxes  |                                                                 11 |
| Output size          |                                                   25,253,171 bytes |
| Output SHA-256       | `480cd8fa0e8b14e6315add9808aec8a26897d1b44680bcd4fe751963d0eaa1e2` |

The output retained the source scan and extracted this text:

```text
CLEARSCAN EDIT TEST 2026
The edit target is the final digit.
```

QPDF and the five-reader job verifier passed. The exact model names, versions, and hashes are present in the job result under `runs/milestone-6/linux-container-proof/`.

## Cloudflare build and dry-run proof

The final dry run built the actual Linux Dockerfile and reported 22 static files plus a 319.86 KiB Worker upload before compression. Wrangler listed all intended bindings:

- `LINUX_ENGINE`: `PdfLinuxContainer` Durable Object;
- `PDF_JOB_WORKFLOW`: `PdfJobWorkflow`;
- `CONTROL_DB`: D1;
- `ARTIFACTS`: R2;
- `API_RATE_LIMITER` and `JOB_RATE_LIMITER`;
- `ASSETS` and the hosted policy variables.

This run caught and fixed a real deployment regression. The original script targeted a stale `dist/wrangler.json`, so Wrangler misleadingly reported a successful asset-only dry run with no bindings. It now targets `dist/pdf_manipulation_web/wrangler.json`, and a deterministic validator prevents that failure mode from returning.

The live Wrangler account check succeeds through the existing API token. Read-only inventories show that `pdf-workbench-control`, `pdf-workbench-artifacts`, and the PDF Workbench Container have yet to be created; existing unrelated D1 databases and R2 buckets remain untouched. The production Access team domain and audience also remain unset. A read-only Access organization request returned HTTP 403, so the current token cannot discover or configure that identity layer. Worker account authentication is ready, while resource creation, Access permission, and identity policy still require deployment authorization.

## Local Cloudflare Container blocker

The following isolation sequence was repeated with Wrangler 4.112.0:

1. The Vite/Worker runtime started and served `/api/health` successfully.
1. `/api/v1/capabilities` resolved the Container Durable Object, waited approximately 21.4 seconds, and returned `Failed to start container: Container failed to start` with workerd's `kj/timer.c++:30 overloaded: operation timed out` diagnostic.
1. Exporting the package's required `ContainerProxy`, enabling and disabling container internet, using a fresh actor ID, and allowing the Dockerfile's default entrypoint left the failure unchanged.
1. Replacing the PDF image with a minimal BusyBox `httpd` image on the same required port produced the same workerd timeout. No application container was created; only Wrangler's `proxy-everything` sidecar appeared.
1. The real image started in under one second through Docker and completed both jobs above, isolating the failure away from Python, uv, OCR, model loading, the image entrypoint, and port 8766.

Cloudflare's open [containers issue 155](https://github.com/cloudflare/containers/issues/155) documents local image/tag/monitor race failures in the same subsystem. It supports the subsystem-level diagnosis without establishing the exact root cause of this workerd timeout.

## Verification

- 128 Python service, engine, corpus, and regression tests passed.
- 71 browser and Worker tests across 19 files passed.
- Contract generation, Ultracite, TypeScript application and Worker typechecking, Ruff, `ty`, and Vulture passed.
- The focused hosted HTTP test passed after its IPv4/IPv6 address typing was corrected.
- Locked Python and Bun dependency audits reported no known vulnerabilities.
- REUSE covered 391 of 391 files. The inventory covered 86 Python packages, 225 JavaScript packages, and seven declared assets with zero violations.
- The production build and binding-aware Wrangler dry run passed.

## Still open before the acceptance gate

- Create the real D1 database and R2 bucket, bind Cloudflare Access, set the production signing secret, deploy a private hostname, and exercise the complete upload/Workflow/Container/download/delete path. Wrangler is already authenticated; the named PDF Workbench resources are absent.
- Measure actual Cloudflare Container cold start, CPU time, memory, disk, concurrency, throughput, and total job cost. Only platform measurements qualify these production properties.
- Exercise R2 retention, deletion, multipart abort, Workflow retry, Container-restart recovery, cancellation, and cleanup against remote services.
- Add a malware scanner before accepting public uploads. The current PDF/header/hash/object/decompression guards address format and resource abuse; malware detection is a separate gate.
- Display measured hosted time and cost before upload. Estimates remain hidden until a real platform sample exists.
- Compare identical browser, local CPU, hosted CPU, and eventual GPU requests. The roadmap's GPU runner must live outside Cloudflare Containers.

The next useful action is a private Cloudflare deployment; local adapter code is complete for this checkpoint. That step needs the target account, hostname, Access audience/team domain, signing secret, and approval of the provisional `standard-2` instance and one-hour retention policy.
