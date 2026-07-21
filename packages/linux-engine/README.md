# PDF Linux engine

This package is the reference Linux implementation of the shared document-engine contract. One in-process `LinuxEngineService` supplies the CLI and HTTP/job adapters; transport code delegates every PDF operation to that service.

The engine preserves the uploaded bytes as an immutable source, applies mutations to a copy-on-write revision, and commits only after PyMuPDF, pikepdf, PDFium, QPDF, and Poppler independently reopen or validate the result. Durable service mode stores documents, revisions, jobs, idempotency records, and progress events in SQLite.

Start the loopback service from the repository root:

```sh
uv run --locked pdf-linux-engine serve --host 127.0.0.1 --port 8766 --state-dir runs/linux-engine
```

Use the same in-process implementation without starting a server:

```sh
uv run --locked pdf-linux-engine capabilities
uv run --locked pdf-linux-engine inspect path/to/document.pdf
uv run --locked pdf-linux-engine verify path/to/document.pdf
uv run --locked pdf-linux-engine visual-diff before.pdf after.pdf --expected-bounds LEFT BOTTOM RIGHT TOP
uv run --locked pdf-linux-engine corpus --output-dir outputs/milestone-1/corpus
uv run --locked pdf-linux-engine benchmark --output-dir outputs/milestone-1/library-matrix
```

HTTP mutations return an asynchronous job by default. Poll `GET /v1/jobs/{jobId}`, stream `GET /v1/jobs/{jobId}/events` with `Accept: text/event-stream`, or cancel at a safe copy-on-write boundary with `DELETE /v1/jobs/{jobId}`. Add `?wait=1` to the job submission route only when a synchronous caller deliberately wants to wait.

Build the digest-pinned, non-root Linux image from the repository root:

```sh
docker build -f packages/linux-engine/Dockerfile -t pdf-workbench-linux-engine:local .
docker run --rm -p 127.0.0.1:8766:8766 -v pdf-workbench-data:/data pdf-workbench-linux-engine:local
```
