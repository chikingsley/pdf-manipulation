export const DELETE_CONFIRMATION_PREFIX = "Press “Confirm delete”";

export type TextRunNavigationKey =
  | "ArrowDown"
  | "ArrowLeft"
  | "ArrowRight"
  | "ArrowUp"
  | "End"
  | "Home";

export class OperationGate {
  private active: boolean;

  constructor() {
    this.active = false;
  }

  tryAcquire(): boolean {
    if (this.active) {
      return false;
    }
    this.active = true;
    return true;
  }

  release(): void {
    this.active = false;
  }
}

export function statusAfterDeleteCancellation(
  status: string,
  pageIndex: number
): string {
  if (!status.startsWith(DELETE_CONFIRMATION_PREFIX)) {
    return status;
  }
  return `Page ${pageIndex + 1} selected`;
}

export function nextTextRunIndex(
  currentIndex: number,
  runCount: number,
  key: TextRunNavigationKey
): number {
  if (runCount <= 0) {
    return -1;
  }
  if (key === "Home") {
    return 0;
  }
  if (key === "End") {
    return runCount - 1;
  }
  const delta = key === "ArrowDown" || key === "ArrowRight" ? 1 : -1;
  return Math.min(runCount - 1, Math.max(0, currentIndex + delta));
}

export function fitPageZoom(
  pageWidth: number,
  viewportWidth: number,
  horizontalPadding = 32,
  maximumZoom = 1
): number {
  if (pageWidth <= 0 || viewportWidth <= 0) {
    return maximumZoom;
  }
  const usableWidth = Math.max(1, viewportWidth - horizontalPadding);
  return Math.min(maximumZoom, Math.max(0.25, usableWidth / pageWidth));
}

export function assertExactTextReplacement(
  expectedText: string,
  actualText: string
): void {
  if (actualText === expectedText) {
    return;
  }
  throw new Error(
    "The embedded font could not represent every requested character. The PDF was restored unchanged."
  );
}
