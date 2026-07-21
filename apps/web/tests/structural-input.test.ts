import { describe, expect, it } from "vitest";

import {
  parsePageGroups,
  parsePageRanges,
  parsePageSelection,
  retainValidPageSelection,
} from "../src/structural-input";

describe("structural page input", () => {
  it("converts one-based pages and ranges to contract indexes", () => {
    expect(parsePageSelection("1-3, 5", 6)).toEqual([0, 1, 2, 4]);
    expect(parsePageRanges("1-3, 5", 6)).toEqual([
      { endPageIndex: 2, startPageIndex: 0 },
      { endPageIndex: 4, startPageIndex: 4 },
    ]);
  });

  it("parses semicolon-separated output groups", () => {
    expect(parsePageGroups("1,3; 2-4", 4)).toEqual([
      [0, 2],
      [1, 2, 3],
    ]);
  });

  it("rejects duplicates, backwards ranges, and missing pages", () => {
    expect(() => parsePageSelection("1-3, 3", 4)).toThrow(
      "Each selected page may appear only once"
    );
    expect(() => parsePageSelection("3-1", 4)).toThrow("runs backwards");
    expect(() => parsePageSelection("5", 4)).toThrow(
      "outside this 4-page document"
    );
  });

  it("clears a stale selection after an operation removes pages", () => {
    expect(retainValidPageSelection("2", 1)).toBe("");
    expect(retainValidPageSelection("1", 1)).toBe("1");
    expect(retainValidPageSelection("", 1)).toBe("");
  });
});
