import type {
  EditableTextRun,
  OutlineItem,
  PdfRect,
} from "@pdf-manipulation/document-engine-contract";

const OUTLINE_SEPARATOR = /\s*\|\s*/u;
const LINE_SEPARATOR = /\r?\n/u;

export function parseOutlineSpec(
  value: string,
  pageCount: number
): OutlineItem[] {
  const lines = value
    .split(LINE_SEPARATOR)
    .map((line) => line.trim())
    .filter(Boolean);
  return lines.map((line, index) => {
    const [levelText, pageText, ...titleParts] = line.split(OUTLINE_SEPARATOR);
    const level = Number(levelText);
    const pageNumber = Number(pageText);
    const title = titleParts.join(" | ").trim();
    if (!Number.isInteger(level) || level < 1) {
      throw new Error(`Bookmark line ${index + 1} needs a positive level`);
    }
    if (
      !Number.isInteger(pageNumber) ||
      pageNumber < 1 ||
      pageNumber > pageCount
    ) {
      throw new Error(
        `Bookmark line ${index + 1} needs a page from 1 to ${pageCount}`
      );
    }
    if (!title) {
      throw new Error(`Bookmark line ${index + 1} needs a title`);
    }
    return { level, pageIndex: pageNumber - 1, title };
  });
}

export function outlineSpecFromItems(items: OutlineItem[]): string {
  return items
    .map((item) => `${item.level} | ${item.pageIndex + 1} | ${item.title}`)
    .join("\n");
}

export function textForSelection(
  runs: EditableTextRun[],
  selection: PdfRect
): string {
  return runs
    .filter((run) => rectanglesOverlap(run.bounds, selection))
    .map((run) => run.text.trim())
    .filter(Boolean)
    .join(" ");
}

function rectanglesOverlap(left: PdfRect, right: PdfRect): boolean {
  return (
    left.left < right.right &&
    left.right > right.left &&
    left.bottom < right.top &&
    left.top > right.bottom
  );
}
