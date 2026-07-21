import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const RULE_BODY_PATTERN = /\.visually-hidden\s*\{(?<body>[^}]*)\}/u;
const LEFT_ORIGIN_PATTERN = /\bleft:\s*0;/u;
const TOP_ORIGIN_PATTERN = /\btop:\s*0;/u;
const COMPACT_TASK_BUTTON_PATTERN =
  /\.landing-tools button\s*\{[^}]*min-height:\s*32px;/su;
const CENTERED_MERGE_HEADING_PATTERN =
  /\.merge-staging-heading\s*\{[^}]*align-items:\s*center;[^}]*min-height:\s*40px;/su;

describe("editor style regressions", () => {
  it("pins hidden file inputs so choosing an asset cannot scroll the editor shell", async () => {
    const styles = await readFile(
      fileURLToPath(new URL("../src/styles.css", import.meta.url)),
      "utf8"
    );
    const body = RULE_BODY_PATTERN.exec(styles)?.groups?.body;

    expect(body).toBeDefined();
    expect(body).toMatch(LEFT_ORIGIN_PATTERN);
    expect(body).toMatch(TOP_ORIGIN_PATTERN);
  });

  it("keeps the landing page task-first without duplicate PDF action copy", async () => {
    const app = await readFile(
      fileURLToPath(new URL("../src/app.tsx", import.meta.url)),
      "utf8"
    );

    expect(app).toContain('label: "Edit"');
    expect(app).toContain('label: "Merge"');
    expect(app).toContain('label: "Unlock"');
    expect(app).not.toContain("Work on the real PDF.");
    expect(app).not.toContain("Drop a PDF here");
    expect(app).not.toContain("Advanced processing");
    expect(app).not.toContain("Files stay in this browser");
    expect(app).toContain('aria-label="PDFs selected for merge"');
    expect(app).toContain('aria-label="Annotate"');
    expect(app).not.toContain('aria-label="Review"');
    expect(app).toContain("Text regions");
  });

  it("keeps the landing task list and merge summary compact", async () => {
    const styles = await readFile(
      fileURLToPath(new URL("../src/styles.css", import.meta.url)),
      "utf8"
    );
    expect(styles).toMatch(COMPACT_TASK_BUTTON_PATTERN);
    expect(styles).toMatch(CENTERED_MERGE_HEADING_PATTERN);
  });

  it("reads drag origins from the browser payload instead of React timing", async () => {
    const app = await readFile(
      fileURLToPath(new URL("../src/app.tsx", import.meta.url)),
      "utf8"
    );

    expect(app).toContain(
      'event.dataTransfer.setData("text/plain", String(pageIndex))'
    );
    expect(app).toContain(
      "const sourceIndex = dragSourceIndex(event, draggedPageIndex)"
    );
    expect(app).toContain("const sourceIndex = dragSourceIndex(");
  });
});
