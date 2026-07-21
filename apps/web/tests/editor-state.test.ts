import { describe, expect, it } from "vitest";

import {
  assertExactTextReplacement,
  fitPageZoom,
  nextTextRunIndex,
  OperationGate,
  statusAfterDeleteCancellation,
} from "../src/editor-state";

describe("editor interaction state", () => {
  it("clears stale delete guidance when confirmation is cancelled", () => {
    expect(
      statusAfterDeleteCancellation(
        "Press “Confirm delete” to remove page 2",
        0
      )
    ).toBe("Page 1 selected");
    expect(statusAfterDeleteCancellation("Exported resume-edited.pdf", 0)).toBe(
      "Exported resume-edited.pdf"
    );
  });

  it("provides bounded arrow, home, and end navigation for text objects", () => {
    expect(nextTextRunIndex(4, 10, "ArrowRight")).toBe(5);
    expect(nextTextRunIndex(0, 10, "ArrowLeft")).toBe(0);
    expect(nextTextRunIndex(4, 10, "Home")).toBe(0);
    expect(nextTextRunIndex(4, 10, "End")).toBe(9);
    expect(nextTextRunIndex(0, 0, "ArrowDown")).toBe(-1);
  });

  it("fits a letter-size page inside narrow review viewports", () => {
    const phoneZoom = fitPageZoom(612, 390);
    const narrowZoom = fitPageZoom(612, 320);

    expect(612 * phoneZoom).toBeLessThanOrEqual(390 - 32);
    expect(612 * narrowZoom).toBeLessThanOrEqual(320 - 32);
    expect(fitPageZoom(612, 1400)).toBe(1);
  });

  it("rejects a replacement when an embedded subset font drops a glyph", () => {
    expect(() =>
      assertExactTextReplacement("2022 to July 2026", "2022 to uly 2026")
    ).toThrow("embedded font could not represent every requested character");
    expect(() =>
      assertExactTextReplacement("2022 to 2026", "2022 to 2026")
    ).not.toThrow();
  });

  it("synchronously rejects overlapping document mutations", () => {
    const gate = new OperationGate();

    expect(gate.tryAcquire()).toBe(true);
    expect(gate.tryAcquire()).toBe(false);
    gate.release();
    expect(gate.tryAcquire()).toBe(true);
  });
});
