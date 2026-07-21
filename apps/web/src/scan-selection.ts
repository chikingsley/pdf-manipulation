import type {
  OcrPageRecord,
  PdfPageInfo,
  PdfRect,
} from "@pdf-manipulation/document-engine-contract";

const MIN_LINE_OVERLAP = 0.2;

interface RasterRect {
  bottom: number;
  left: number;
  right: number;
  top: number;
}

function lineRasterRect(
  line: OcrPageRecord["lines"][number]
): RasterRect | null {
  if (line.bbox) {
    return line.bbox;
  }
  if (line.words.length === 0) {
    return null;
  }
  return {
    bottom: Math.max(...line.words.map((word) => word.bbox.bottom)),
    left: Math.min(...line.words.map((word) => word.bbox.left)),
    right: Math.max(...line.words.map((word) => word.bbox.right)),
    top: Math.min(...line.words.map((word) => word.bbox.top)),
  };
}

function toPdfRect(
  rect: RasterRect,
  record: OcrPageRecord,
  page: PdfPageInfo
): PdfRect {
  const scaleX = page.width / record.width;
  const scaleY = page.height / record.height;
  return {
    bottom: page.height - rect.bottom * scaleY,
    left: rect.left * scaleX,
    right: rect.right * scaleX,
    top: page.height - rect.top * scaleY,
  };
}

function overlapFraction(selection: PdfRect, candidate: PdfRect): number {
  const width = Math.max(
    0,
    Math.min(selection.right, candidate.right) -
      Math.max(selection.left, candidate.left)
  );
  const height = Math.max(
    0,
    Math.min(selection.top, candidate.top) -
      Math.max(selection.bottom, candidate.bottom)
  );
  const candidateArea =
    (candidate.right - candidate.left) * (candidate.top - candidate.bottom);
  return candidateArea > 0 ? (width * height) / candidateArea : 0;
}

export function ocrSourceTextForSelection(
  records: OcrPageRecord[],
  page: PdfPageInfo,
  selection: PdfRect
): string {
  const record = records.find(
    (candidate) => candidate.page_number === page.index + 1
  );
  if (!record) {
    return "";
  }
  return record.lines
    .flatMap((line) => {
      const rasterRect = lineRasterRect(line);
      if (!rasterRect) {
        return [];
      }
      const bounds = toPdfRect(rasterRect, record, page);
      if (overlapFraction(selection, bounds) < MIN_LINE_OVERLAP) {
        return [];
      }
      const text = line.text.trim();
      return text ? [{ rasterTop: rasterRect.top, text }] : [];
    })
    .sort((left, right) => left.rasterTop - right.rasterTop)
    .map((line) => line.text)
    .join("\n");
}
