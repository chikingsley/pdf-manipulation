import type {
  OcrPageRecord,
  PdfPageInfo,
} from "@pdf-manipulation/document-engine-contract";
import { describe, expect, it } from "vitest";

import { ocrSourceTextForSelection } from "../src/scan-selection";

const page: PdfPageInfo = {
  classification: {
    confidence: 0.96,
    evidence: {
      fullPageImageCount: 1,
      hiddenTextCharacterCount: 24,
      hiddenTextObjectCount: 4,
      imageCoverage: 1,
      imageObjectCount: 1,
      visibleTextCharacterCount: 0,
      visibleTextObjectCount: 0,
    },
    reasons: ["full_page_raster", "hidden_searchable_text"],
  },
  height: 792,
  imageCoverage: 1,
  imageObjectCount: 1,
  index: 0,
  lane: "scan",
  rotation: 0,
  textCharacterCount: 24,
  textObjectCount: 4,
  width: 612,
};

const record: OcrPageRecord = {
  dpi: 300,
  height: 3300,
  lines: [
    {
      bbox: { bottom: 540, left: 300, right: 2167, top: 357 },
      id: "line-1",
      text: "CLEARSCAN EDIT TEST 2026",
      words: [],
    },
    {
      bbox: { bottom: 900, left: 300, right: 1500, top: 800 },
      id: "line-2",
      text: "Another line",
      words: [],
    },
  ],
  page_number: 1,
  plain_text: "CLEARSCAN EDIT TEST 2026\nAnother line",
  source_image: "control-scan.png",
  width: 2550,
};

describe("ocrSourceTextForSelection", () => {
  it("maps top-left OCR geometry into the PDF selection space", () => {
    const result = ocrSourceTextForSelection([record], page, {
      bottom: 662,
      left: 72,
      right: 520,
      top: 708,
    });

    expect(result).toBe("CLEARSCAN EDIT TEST 2026");
  });

  it("does not seed replacement text from a nearby unselected line", () => {
    const result = ocrSourceTextForSelection([record], page, {
      bottom: 500,
      left: 72,
      right: 520,
      top: 550,
    });

    expect(result).toBe("");
  });

  it("ignores OCR records for a different page", () => {
    expect(
      ocrSourceTextForSelection([{ ...record, page_number: 2 }], page, {
        bottom: 662,
        left: 72,
        right: 520,
        top: 708,
      })
    ).toBe("");
  });
});
