import type { EditableTextRun } from "@pdf-manipulation/document-engine-contract";
import { describe, expect, it } from "vitest";

import { resolvePreferredRun } from "../src/engine/run-selection";

function run(id: string, text: string, left: number): EditableTextRun {
  return {
    bounds: { bottom: 10, left, right: left + 40, top: 20 },
    color: { alpha: 255, blue: 0, green: 0, red: 0 },
    fontFamily: "Liberation Sans",
    fontName: "Liberation Sans",
    fontSize: 10,
    id,
    matrix: { a: 1, b: 0, c: 0, d: 1, e: left, f: 10 },
    pageIndex: 0,
    text,
  };
}

describe("edited-run selection", () => {
  it("does not trust a stale opaque ID after a Linux rewrite", () => {
    const preferred = run("p0:b32:l0:s0", "May 2028", 509);
    const staleId = run("p0:b32:l0:s0", "2022 to Present", 500);
    const rewritten = run("p0:b73:l0:s0", "May 2028", 509.1);

    expect(resolvePreferredRun([staleId, rewritten], preferred)).toBe(
      rewritten
    );
  });
});
