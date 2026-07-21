import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { PdfiumDocumentEngine } from "../src/engine/pdfium-document-engine";

interface SpikeReport {
  after: {
    findOccurrenceCount: number;
    objectCount: number;
    replacementOccurrenceCount: number;
    runText: string;
    sha256: string;
  };
  before: {
    findOccurrenceCount: number;
    lane: string;
    objectCount: number;
    replacementOccurrenceCount: number;
    runText: string;
    sha256: string;
  };
  edit: {
    find: string;
    pageIndex: number;
    replace: string;
    runId: string;
  };
  input: string;
  output: string;
  proof: {
    directTextObjectMutation: boolean;
    findOccurrencesReducedByOne: boolean;
    noPageObjectAdded: boolean;
    replacementExtracts: boolean;
  };
}

function usage(): never {
  throw new Error(
    "Usage: bun run spike:pdfium -- <input.pdf> <output.pdf> --find <text> --replace <text> [--page <1-based>]"
  );
}

function argument(name: string): string {
  const index = process.argv.indexOf(name);
  const value = index >= 0 ? process.argv[index + 1] : undefined;
  if (!value) {
    usage();
  }
  return value;
}

function sha256(bytes: Uint8Array): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function occurrenceCount(haystack: string, needle: string): number {
  if (!needle) {
    return 0;
  }
  return haystack.split(needle).length - 1;
}

async function main(): Promise<void> {
  const positional = process.argv.slice(2).filter((value, index, values) => {
    if (index > 0 && values[index - 1]?.startsWith("--")) {
      return false;
    }
    return !value.startsWith("--");
  });
  const [inputPath, outputPath] = positional;
  if (!(inputPath && outputPath)) {
    usage();
  }
  const find = argument("--find");
  const replace = argument("--replace");
  const pageIndex =
    Number.parseInt(
      process.argv.includes("--page") ? argument("--page") : "1",
      10
    ) - 1;

  const wasmUrl = import.meta.resolve("@embedpdf/pdfium/pdfium.wasm");
  const wasmBinary = await readFile(fileURLToPath(wasmUrl));
  const inputBytes = await readFile(inputPath);
  const engine = await PdfiumDocumentEngine.create(wasmBinary);

  try {
    const document = await engine.load(inputBytes, path.basename(inputPath));
    const beforeExtractedText = await engine.extractText(pageIndex);
    const runs = await engine.getTextRuns(pageIndex);
    const target = runs.find((run) => run.text.includes(find));
    if (!target) {
      const preview = runs
        .slice(0, 30)
        .map((run) => `${run.id} ${JSON.stringify(run.text)}`)
        .join("\n");
      throw new Error(
        `Could not find ${JSON.stringify(find)} in a text object. Runs:\n${preview}`
      );
    }
    const replacementText = target.text.replace(find, replace);
    const result = await engine.replaceText(target.id, replacementText);
    const outputBytes = await engine.save();
    await mkdir(path.dirname(outputPath), { recursive: true });
    await writeFile(outputPath, outputBytes);

    await engine.load(outputBytes, path.basename(outputPath));
    const extractedText = await engine.extractText(pageIndex);
    const reopenedRun = (await engine.getTextRuns(pageIndex)).find(
      (run) => run.id === target.id
    );
    if (!reopenedRun) {
      throw new Error(
        `Edited run ${target.id} was not present after reopening`
      );
    }

    const report: SpikeReport = {
      after: {
        findOccurrenceCount: occurrenceCount(extractedText, find),
        objectCount: result.objectCountAfter,
        replacementOccurrenceCount: occurrenceCount(extractedText, replace),
        runText: reopenedRun.text,
        sha256: sha256(outputBytes),
      },
      before: {
        findOccurrenceCount: occurrenceCount(beforeExtractedText, find),
        lane: document.lane,
        objectCount: result.objectCountBefore,
        replacementOccurrenceCount: occurrenceCount(
          beforeExtractedText,
          replace
        ),
        runText: result.before.text,
        sha256: sha256(inputBytes),
      },
      edit: {
        find,
        pageIndex,
        replace,
        runId: target.id,
      },
      input: path.resolve(inputPath),
      output: path.resolve(outputPath),
      proof: {
        directTextObjectMutation: reopenedRun.text === replacementText,
        findOccurrencesReducedByOne:
          occurrenceCount(extractedText, find) ===
          occurrenceCount(beforeExtractedText, find) - 1,
        noPageObjectAdded: result.objectCountBefore === result.objectCountAfter,
        replacementExtracts: extractedText.includes(replace),
      },
    };
    const reportPath = `${outputPath}.spike.json`;
    await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`);
    process.stdout.write(
      `${JSON.stringify(report, null, 2)}\nreport: ${reportPath}\n`
    );

    if (Object.values(report.proof).some((passed) => !passed)) {
      process.exitCode = 1;
    }
  } finally {
    engine.destroy();
  }
}

await main();
