const PAGE_TOKEN_PATTERN = /^(\d+)(?:\s*-\s*(\d+))?$/u;

export interface ParsedPageRange {
  endPageIndex: number;
  startPageIndex: number;
}

function parseToken(token: string, pageCount: number): ParsedPageRange {
  const match = PAGE_TOKEN_PATTERN.exec(token.trim());
  if (!match) {
    throw new Error(`“${token.trim() || token}” is not a page or page range`);
  }
  const startPage = Number(match[1]);
  const endPage = Number(match[2] ?? match[1]);
  if (startPage < 1 || endPage < 1) {
    throw new Error("Page numbers start at 1");
  }
  if (endPage < startPage) {
    throw new Error(`Page range ${startPage}-${endPage} runs backwards`);
  }
  if (endPage > pageCount) {
    throw new Error(
      `Page ${endPage} is outside this ${pageCount}-page document`
    );
  }
  return { endPageIndex: endPage - 1, startPageIndex: startPage - 1 };
}

function tokens(value: string, separator: string): string[] {
  const parsed = value
    .split(separator)
    .map((token) => token.trim())
    .filter(Boolean);
  if (parsed.length === 0) {
    throw new Error("Enter at least one page number");
  }
  return parsed;
}

export function parsePageRanges(
  value: string,
  pageCount: number
): ParsedPageRange[] {
  return tokens(value, ",").map((token) => parseToken(token, pageCount));
}

export function parsePageSelection(value: string, pageCount: number): number[] {
  const pages = parsePageRanges(value, pageCount).flatMap((range) =>
    Array.from(
      { length: range.endPageIndex - range.startPageIndex + 1 },
      (_, offset) => range.startPageIndex + offset
    )
  );
  if (new Set(pages).size !== pages.length) {
    throw new Error("Each selected page may appear only once");
  }
  return pages;
}

export function parsePageGroups(value: string, pageCount: number): number[][] {
  return tokens(value, ";").map((group) =>
    parsePageSelection(group, pageCount)
  );
}

export function retainValidPageSelection(
  value: string,
  pageCount: number
): string {
  if (value.trim() === "") {
    return value;
  }
  try {
    parsePageSelection(value, pageCount);
    return value;
  } catch {
    return "";
  }
}
