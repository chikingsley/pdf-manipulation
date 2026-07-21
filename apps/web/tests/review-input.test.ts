import { describe, expect, it } from "vitest";

import {
  outlineSpecFromItems,
  parseOutlineSpec,
  textForSelection,
} from "../src/review-input";

describe("review input", () => {
  it("parses the visible one-based bookmark format", () => {
    const items = parseOutlineSpec(
      "1 | 1 | Introduction\n2 | 2 | Evidence | Appendix",
      3
    );
    expect(items).toEqual([
      { level: 1, pageIndex: 0, title: "Introduction" },
      { level: 2, pageIndex: 1, title: "Evidence | Appendix" },
    ]);
    expect(outlineSpecFromItems(items)).toBe(
      "1 | 1 | Introduction\n2 | 2 | Evidence | Appendix"
    );
  });

  it("rejects invalid bookmark pages with the offending line", () => {
    expect(() => parseOutlineSpec("1 | 4 | Outside", 3)).toThrow(
      "Bookmark line 1 needs a page from 1 to 3"
    );
  });

  it("collects only text runs touched by a review selection", () => {
    const shared = {
      color: { alpha: 255, blue: 0, green: 0, red: 0 },
      fontFamily: "Helvetica",
      fontName: "Helvetica",
      fontSize: 12,
      matrix: { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 },
      pageIndex: 0,
    };
    expect(
      textForSelection(
        [
          {
            ...shared,
            bounds: { bottom: 680, left: 70, right: 180, top: 710 },
            id: "one",
            text: "SECRET",
          },
          {
            ...shared,
            bounds: { bottom: 600, left: 70, right: 180, top: 630 },
            id: "two",
            text: "outside",
          },
        ],
        { bottom: 675, left: 65, right: 190, top: 715 }
      )
    ).toBe("SECRET");
  });
});
