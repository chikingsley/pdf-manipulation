import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { access, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import {
  DOCUMENT_ENGINE_CONTRACT_VERSION,
  type DocumentEngine,
  type DocumentLane,
  type EngineCapabilities,
  type OcrPageRecord,
  operationRequestSchema,
} from "@pdf-manipulation/document-engine-contract";

import { LinuxServiceDocumentEngine } from "../src/engine/linux-service-document-engine";
import { PdfiumDocumentEngine } from "../src/engine/pdfium-document-engine";
import { occultaFontBytes } from "../src/ocr/occulta-font";
import { parseOcrJsonl } from "../src/ocr/parse-jsonl";

interface DirectEditCase {
  find: string;
  page: number;
  replace: string;
}

interface CorpusCase {
  description: string;
  directEdit?: DirectEditCase;
  expectedLane: DocumentLane;
  expectedPages: number;
  extractContains?: string;
  extractPage?: number;
  id: string;
  input: string;
  ocrContains?: string;
  ocrPage?: number;
  ocrSidecar?: string;
  required: boolean;
}

interface CorpusManifest {
  cases: CorpusCase[];
  version: number;
}

interface BackendDefinition {
  create: () => Promise<DocumentEngine>;
  id: string;
  label: string;
}

type ResultStatus = "failed" | "input-missing" | "passed" | "unsupported";

interface BackendCaseResult {
  details: Record<string, unknown>;
  durationMs: number;
  engine: EngineCapabilities;
  error?: string;
  operation?: Record<string, unknown>;
  outputSha256?: string | null;
  proof: Record<string, boolean>;
  sourceSha256?: string | null;
  status: ResultStatus;
}

interface CorpusCaseResult {
  backends: Record<string, BackendCaseResult>;
  description: string;
  id: string;
  input: string;
  operationSpec?: Record<string, unknown>;
  operationSpecSha256?: string;
  required: boolean;
  sourceSha256?: string;
  sourceSizeBytes?: number;
}

const repositoryRoot = path.resolve(import.meta.dir, "../../..");
const outputDirectory = path.join(repositoryRoot, "outputs/corpus-audit");
const auditRenderScale = 150 / 72;
const manifestPath = path.join(
  repositoryRoot,
  "apps/web/tests/corpus/manifest.json"
);
const execFileAsync = promisify(execFile);

function resolveCorpusPath(value: string): string {
  return path.isAbsolute(value) ? value : path.join(repositoryRoot, value);
}

function sha256(bytes: Uint8Array | string): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function canonicalSha256(value: unknown): string {
  const normalize = (item: unknown): unknown => {
    if (Array.isArray(item)) {
      return item.map(normalize);
    }
    if (item && typeof item === "object") {
      return Object.fromEntries(
        Object.entries(item)
          .sort(([left], [right]) => left.localeCompare(right))
          .map(([key, child]) => [key, normalize(child)])
      );
    }
    return item;
  };
  return sha256(JSON.stringify(normalize(value)));
}

function occurrenceCount(haystack: string, needle: string): number {
  return needle ? haystack.split(needle).length - 1 : 0;
}

function changedPixels(
  left: Uint8ClampedArray,
  right: Uint8ClampedArray
): number {
  if (left.length !== right.length) {
    return Math.max(left.length, right.length);
  }
  let changed = 0;
  for (let index = 0; index < left.length; index += 4) {
    if (
      left[index] !== right[index] ||
      left[index + 1] !== right[index + 1] ||
      left[index + 2] !== right[index + 2] ||
      left[index + 3] !== right[index + 3]
    ) {
      changed += 1;
    }
  }
  return changed;
}

function validOcrWordCount(records: OcrPageRecord[]): number {
  return records
    .flatMap((record) => record.lines.flatMap((line) => line.words))
    .filter(
      (word) =>
        (word.corrected_text || word.text).trim() &&
        word.bbox.right > word.bbox.left &&
        word.bbox.bottom > word.bbox.top
    ).length;
}

async function qpdfCheck(filename: string): Promise<boolean> {
  try {
    await execFileAsync("qpdf", ["--check", filename]);
    return true;
  } catch {
    return false;
  }
}

function executionRecord(capabilities: EngineCapabilities): EngineCapabilities {
  return {
    ...capabilities,
    acceleration: capabilities.acceleration.map((item) => ({ ...item })),
    engine: {
      ...capabilities.engine,
      libraries: capabilities.engine.libraries.map((item) => ({ ...item })),
      licenses: capabilities.engine.licenses.map((item) => ({ ...item })),
    },
    models: capabilities.models.map((item) => ({ ...item })),
  };
}

function unsupportedResult(
  capabilities: EngineCapabilities,
  capability: string,
  started: number,
  details: Record<string, unknown>
): BackendCaseResult {
  return {
    details: { ...details, unsupportedCapability: capability },
    durationMs: performance.now() - started,
    engine: executionRecord(capabilities),
    proof: {},
    status: "unsupported",
  };
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: One backend-neutral workflow records digital, OCR, and extraction proof in the same result shape.
async function auditBackendCase(
  backend: BackendDefinition,
  capabilities: EngineCapabilities,
  entry: CorpusCase,
  input: string,
  inputBytes: Uint8Array
): Promise<BackendCaseResult> {
  const started = performance.now();
  const engine = await backend.create();
  try {
    const document = await engine.load(inputBytes, path.basename(input));
    const proof: Record<string, boolean> = {
      lane: document.lane === entry.expectedLane,
      pageCount: document.pageCount === entry.expectedPages,
    };
    const details: Record<string, unknown> = {
      lane: document.lane,
      pageCount: document.pageCount,
    };

    if (entry.directEdit) {
      if (!capabilities.capabilities.includes("text.replace")) {
        return unsupportedResult(
          capabilities,
          "text.replace",
          started,
          details
        );
      }
      const edit = entry.directEdit;
      const pageIndex = edit.page - 1;
      const beforeText = await engine.extractText(pageIndex);
      const beforeRender = await engine.renderPage(pageIndex, auditRenderScale);
      const target = (await engine.getTextRuns(pageIndex)).find((run) =>
        run.text.includes(edit.find)
      );
      if (!target) {
        throw new Error(
          `Could not find ${JSON.stringify(edit.find)} on page ${edit.page}`
        );
      }
      const replacementText = target.text.replace(edit.find, edit.replace);
      const operation = operationRequestSchema.parse({
        capability: "text.replace",
        contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
        documentId: document.id ?? `${entry.id}-${backend.id}`,
        expectedArtifacts: ["document"],
        input: { runId: target.id, text: replacementText },
        quality: "reference",
        requestId: `${entry.id}-${backend.id}-replace`,
        sourceSha256: sha256(inputBytes),
      });
      const replacement = await engine.replaceText(target.id, replacementText);
      const outputBytes = await engine.save();
      const output = path.join(
        outputDirectory,
        `${entry.id}-${backend.id}-edited.pdf`
      );
      await writeFile(output, outputBytes);
      await engine.load(outputBytes, path.basename(output));
      const afterText = await engine.extractText(pageIndex);
      const reopenedRuns = await engine.getTextRuns(pageIndex);
      const sameIdentifier = reopenedRuns.find(
        (run) => run.id === target.id && run.text === replacementText
      );
      const reopened =
        sameIdentifier ??
        reopenedRuns.find((run) => run.text === replacementText);
      const afterRender = await engine.renderPage(pageIndex, auditRenderScale);
      proof.directObjectMutation = reopened?.text === replacementText;
      proof.objectCountStable =
        replacement.objectCountAfter === replacement.objectCountBefore;
      proof.findOccurrenceReduced =
        occurrenceCount(afterText, edit.find) ===
        occurrenceCount(beforeText, edit.find) - 1;
      proof.replacementExtracts = afterText.includes(edit.replace);
      proof.qpdf = await qpdfCheck(output);
      details.directEdit = {
        afterFont: reopened?.fontName,
        beforeFont: target.fontName,
        changedPixels: changedPixels(beforeRender.rgba, afterRender.rgba),
        objectCountAfter: replacement.objectCountAfter,
        objectCountBefore: replacement.objectCountBefore,
        output,
        runIdAfter: reopened?.id,
        runIdBefore: target.id,
      };
      return {
        details,
        durationMs: performance.now() - started,
        engine: executionRecord(capabilities),
        operation,
        outputSha256: sha256(outputBytes),
        proof,
        status: Object.values(proof).every(Boolean) ? "passed" : "failed",
      };
    }

    if (entry.ocrSidecar && entry.ocrPage) {
      if (!capabilities.capabilities.includes("ocr.searchable-layer.add")) {
        return unsupportedResult(
          capabilities,
          "ocr.searchable-layer.add",
          started,
          details
        );
      }
      const sidecar = resolveCorpusPath(entry.ocrSidecar);
      const records = parseOcrJsonl(await readFile(sidecar, "utf8"));
      const [firstRecord] = records;
      if (!firstRecord) {
        throw new Error(`No OCR records found in ${sidecar}`);
      }
      const pageIndex = entry.ocrPage - 1;
      const beforeRender = await engine.renderPage(pageIndex, auditRenderScale);
      const expectedWords = validOcrWordCount(records);
      const result = await engine.addSearchableTextLayer(records, {
        glyphlessFontBytes: occultaFontBytes(),
      });
      const outputBytes = await engine.save();
      const output = path.join(
        outputDirectory,
        `${entry.id}-${backend.id}-searchable.pdf`
      );
      await writeFile(output, outputBytes);
      await engine.load(outputBytes, path.basename(output));
      const afterRender = await engine.renderPage(pageIndex, auditRenderScale);
      const extractedText = await engine.extractText(pageIndex);
      const pixelChanges = changedPixels(beforeRender.rgba, afterRender.rgba);
      const expectedText = entry.ocrContains ?? firstRecord.plain_text;
      proof.ocrWordsInserted = result.wordsInserted === expectedWords;
      proof.visualLayerUnchanged = pixelChanges === 0;
      proof.ocrTextExtracts = extractedText.includes(expectedText);
      proof.qpdf = await qpdfCheck(output);
      details.ocr = {
        expectedWords,
        extractedCharacters: extractedText.length,
        output,
        pagesApplied: result.pagesApplied,
        pixelChanges,
        renderDpi: 150,
        sidecarSha256: sha256(await readFile(sidecar)),
        wordsInserted: result.wordsInserted,
      };
      return {
        details,
        durationMs: performance.now() - started,
        engine: executionRecord(capabilities),
        outputSha256: sha256(outputBytes),
        proof,
        status: Object.values(proof).every(Boolean) ? "passed" : "failed",
      };
    }

    if (entry.extractContains && entry.extractPage) {
      const extractedText = await engine.extractText(entry.extractPage - 1);
      proof.interoperableExtraction = extractedText.includes(
        entry.extractContains
      );
      details.extractCharacters = extractedText.length;
    }
    const outputBytes = await engine.save();
    return {
      details,
      durationMs: performance.now() - started,
      engine: executionRecord(capabilities),
      outputSha256: sha256(outputBytes),
      proof,
      status: Object.values(proof).every(Boolean) ? "passed" : "failed",
    };
  } catch (error) {
    return {
      details: {},
      durationMs: performance.now() - started,
      engine: executionRecord(capabilities),
      error: error instanceof Error ? error.message : String(error),
      proof: {},
      status: "failed",
    };
  } finally {
    engine.dispose();
  }
}

async function discoverBackends(wasmBinary: Uint8Array): Promise<
  {
    capabilities: EngineCapabilities;
    definition: BackendDefinition;
  }[]
> {
  const definitions: BackendDefinition[] = [
    {
      create: () => PdfiumDocumentEngine.create(wasmBinary),
      id: "browser",
      label: "PDFium WASM browser engine",
    },
    {
      create: () =>
        LinuxServiceDocumentEngine.create({
          endpoint: process.env.PDF_LINUX_ENGINE_URL ?? "http://127.0.0.1:8766",
          execution: "local-service",
          remoteUploadConsented: false,
        }),
      id: "linux-local",
      label: "PyMuPDF Linux engine over loopback HTTP",
    },
  ];
  const hostedEndpoint = process.env.PDF_HOSTED_ENGINE_URL;
  if (hostedEndpoint) {
    definitions.push({
      create: () =>
        LinuxServiceDocumentEngine.create({
          endpoint: hostedEndpoint,
          execution: "hosted-service",
          remoteUploadConsented: process.env.PDF_HOSTED_UPLOAD_CONSENT === "1",
        }),
      id: "linux-hosted",
      label: "PyMuPDF Linux engine over hosted HTTP",
    });
  }

  const discovered = await Promise.all(
    definitions.map(async (definition) => {
      try {
        const engine = await definition.create();
        const capabilities = await engine.getCapabilities();
        engine.dispose();
        process.stdout.write(
          `ENABLED ${definition.id}: ${capabilities.engine.name} ${capabilities.engine.version}\n`
        );
        return { capabilities, definition };
      } catch (error) {
        process.stdout.write(`DISABLED ${definition.id}: ${String(error)}\n`);
        return null;
      }
    })
  );
  return discovered.filter((item) => item !== null);
}

function semanticOperation(entry: CorpusCase): Record<string, unknown> | null {
  if (entry.directEdit) {
    return {
      capability: "text.replace",
      find: entry.directEdit.find,
      page: entry.directEdit.page,
      replace: entry.directEdit.replace,
    };
  }
  if (entry.ocrSidecar && entry.ocrPage) {
    return {
      capability: "ocr.searchable-layer.add",
      page: entry.ocrPage,
      sidecar: entry.ocrSidecar,
    };
  }
  if (entry.extractPage) {
    return { capability: "text.extract", page: entry.extractPage };
  }
  return null;
}

async function main(): Promise<void> {
  await mkdir(outputDirectory, { recursive: true });
  const manifestBytes = await readFile(manifestPath);
  const manifest = JSON.parse(manifestBytes.toString()) as CorpusManifest;
  const wasmBinary = await readFile(
    fileURLToPath(import.meta.resolve("@embedpdf/pdfium/pdfium.wasm"))
  );
  const backends = await discoverBackends(wasmBinary);
  if (backends.length === 0) {
    throw new Error("No document engine backend is available");
  }

  const results: CorpusCaseResult[] = [];
  for (const entry of manifest.cases) {
    const input = resolveCorpusPath(entry.input);
    const operationSpec = semanticOperation(entry);
    const result: CorpusCaseResult = {
      backends: {},
      description: entry.description,
      id: entry.id,
      input,
      operationSpec: operationSpec ?? undefined,
      operationSpecSha256: operationSpec
        ? canonicalSha256(operationSpec)
        : undefined,
      required: entry.required,
    };
    try {
      // biome-ignore lint/performance/noAwaitInLoops: Cases are intentionally serialized to respect one-job engine limits and cap WASM memory.
      await access(input);
    } catch {
      for (const { capabilities, definition } of backends) {
        result.backends[definition.id] = {
          details: { missing: true },
          durationMs: 0,
          engine: executionRecord(capabilities),
          outputSha256: null,
          proof: {},
          sourceSha256: null,
          status: "input-missing",
        };
      }
      results.push(result);
      process.stdout.write(
        `${entry.required ? "FAIL" : "SKIP"} ${entry.id}: input missing\n`
      );
      continue;
    }
    const inputBytes = new Uint8Array(await readFile(input));
    result.sourceSha256 = sha256(inputBytes);
    result.sourceSizeBytes = inputBytes.byteLength;
    for (const { capabilities, definition } of backends) {
      // biome-ignore lint/performance/noAwaitInLoops: Backends run serially so the comparison does not distort latency or exhaust memory.
      const backendResult = await auditBackendCase(
        definition,
        capabilities,
        entry,
        input,
        inputBytes
      );
      result.backends[definition.id] = {
        ...backendResult,
        outputSha256: backendResult.outputSha256 ?? null,
        sourceSha256: result.sourceSha256,
      };
      process.stdout.write(
        `${backendResult.status.toUpperCase()} ${entry.id} ${definition.id}${backendResult.error ? `: ${backendResult.error}` : ""}\n`
      );
    }
    results.push(result);
  }

  const failed = results.flatMap((result) =>
    Object.values(result.backends).filter(
      (backend) =>
        backend.status === "failed" ||
        (result.required && backend.status === "input-missing")
    )
  ).length;
  const report = {
    backends: Object.fromEntries(
      backends.map(({ capabilities, definition }) => [
        definition.id,
        {
          capabilities: executionRecord(capabilities),
          label: definition.label,
        },
      ])
    ),
    contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
    failed,
    generatedAt: new Date().toISOString(),
    manifestSha256: sha256(manifestBytes),
    manifestVersion: manifest.version,
    results,
    runner: {
      bun: process.versions.bun,
      platform: process.platform,
    },
    totalBackendResults: results.length * backends.length,
  };
  const reportPath = path.join(outputDirectory, "report.json");
  await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`);
  process.stdout.write(`report=${reportPath}\n`);
  if (failed > 0) {
    process.exitCode = 1;
  }
}

await main();
