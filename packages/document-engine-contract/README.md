# Document engine contract

Backend-neutral types and JSON Schemas shared by the browser engine and the Python Linux engine.

Capability groups are protocol namespaces, not separate engines. For example, `page.*` contains structural page operations while `text.*` contains extraction and replacement operations. An adapter advertises individual capabilities from those groups, so the UI can enable only what that backend genuinely implements.

The TypeScript adapter surface accepts browser-friendly byte arrays. The transport schemas under `schemas/` use artifact references, operation requests, jobs, progress events, warnings, and manifests so a local or hosted service can expose the same behavior without leaking PDFium pointers or framework types.

Regenerate checked-in schemas from the repo root:

```bash
bun run contracts:generate
```
