# License inventory

The repository has three distinct licensing surfaces:

- Source files are annotated through [`REUSE.toml`](../REUSE.toml). `reuse lint` is the source-license gate, and `reuse spdx` produces the source SPDX inventory.
- Python and JavaScript packages are inspected from the exact `uv` and Bun installations. Their versions, declared licenses, license-file hashes, and policy decisions are written to JSON.
- Shipped binary assets are declared in [`assets.toml`](assets.toml). The gate verifies the embedded Occulta bytes and PDFium WASM hash. Any legacy local PaddleX cache left from archived experiments is discovered, hashed, and reported as non-distributed data rather than an active dependency.

Run the complete gate:

```sh
bun run licenses
```

Generate both inventory artifacts under `outputs/licenses/`:

```sh
bun run licenses:report
```

An override in [`overrides.toml`](overrides.toml) is required when package metadata is missing or not valid SPDX. Every override records its evidence and reason so that an upgrade cannot silently turn an unresolved license into an accepted one.

The Paddle/PaddleX optional profile was removed. The locked default inventory is the only supported Linux dependency profile; it must not contain `paddleocr`, `paddlex`, `paddlepaddle`, or `aistudio-sdk`.

The allowlist establishes that a known open-source license was reviewed. It does not replace release-specific notice, corresponding-source, attribution, model-license, or compatibility work.
