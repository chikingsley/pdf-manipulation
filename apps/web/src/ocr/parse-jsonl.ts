import {
  type OcrPageRecord,
  ocrPageRecordSchema,
} from "@pdf-manipulation/document-engine-contract";

const LINE_PATTERN = /\r?\n/u;

function pageValue(value: unknown, label: string): OcrPageRecord {
  const result = ocrPageRecordSchema.safeParse(value);
  if (!result.success) {
    throw new Error(`${label} does not match the canonical OCR page schema`, {
      cause: result.error,
    });
  }
  return result.data;
}

export function parseOcrJsonl(input: string): OcrPageRecord[] {
  const trimmed = input.trim();
  if (!trimmed) {
    throw new Error("The PP-OCRv6 JSONL file contains no page records");
  }

  let parsedDocument: unknown;
  try {
    parsedDocument = JSON.parse(trimmed);
  } catch (error) {
    if (!(error instanceof SyntaxError)) {
      throw error;
    }
  }

  const records = (
    parsedDocument === undefined
      ? trimmed.split(LINE_PATTERN).map((line, index) => {
          try {
            return pageValue(JSON.parse(line), `JSONL line ${index + 1}`);
          } catch (error) {
            if (error instanceof SyntaxError) {
              throw new Error(`JSONL line ${index + 1} is not valid JSON`, {
                cause: error,
              });
            }
            throw error;
          }
        })
      : (Array.isArray(parsedDocument) ? parsedDocument : [parsedDocument]).map(
          (record, index) => pageValue(record, `JSON record ${index + 1}`)
        )
  ).sort((left, right) => left.page_number - right.page_number);
  if (records.length === 0) {
    throw new Error("The PP-OCRv6 JSONL file contains no page records");
  }
  const pageNumbers = new Set<number>();
  for (const record of records) {
    if (pageNumbers.has(record.page_number)) {
      throw new Error(`OCR page ${record.page_number} appears more than once`);
    }
    pageNumbers.add(record.page_number);
  }
  return records;
}
