import type {
  DerivedPdf,
  DocumentComparison,
  DocumentEngine,
  DocumentInspection,
  DocumentSplitOptions,
  DocumentStandardProfile,
  EditableTextRun,
  EngineCapabilities,
  EngineCapability,
  FormFieldInput,
  LoadedPdfDocument,
  OcrPageRecord,
  OutlineItem,
  PdfPageInfo,
  PdfRect,
  SignatureMutationPolicy,
  StandardValidationReport,
  TextFitPolicy,
} from "@pdf-manipulation/document-engine-contract";
import {
  type ChangeEvent,
  type DragEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  startTransition,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import {
  defaultUnlockEngine,
  isTailnetHostname,
  resolveHostedLinuxEndpoint,
} from "./deployment-profile";
import {
  assertExactTextReplacement,
  fitPageZoom,
  nextTextRunIndex,
  OperationGate,
  statusAfterDeleteCancellation,
  type TextRunNavigationKey,
} from "./editor-state";
import { isLoopbackEndpoint } from "./engine/execution-policy";
import type { BrowserOcrControls } from "./engine/pdfium-worker-document-engine";
import { engineRenderScheduler } from "./engine/render-scheduler";
import {
  operationPreferredRun,
  resolvePreferredRun,
} from "./engine/run-selection";
import { DocumentHistoryStore } from "./history-store";
import type { BrowserDevicePreflight } from "./ocr/browser-device-preflight";
import {
  type BrowserOcrBackend,
  type BrowserOcrProfile,
  type BrowserOcrTier,
  browserOcrProfileDefinition,
} from "./ocr/browser-ocr-models";
import { recommendBrowserOcrExecution } from "./ocr/browser-ocr-recommendation";
import type { BrowserOcrCacheInfo } from "./ocr/paddle-ocr-worker-protocol";
import {
  outlineSpecFromItems,
  parseOutlineSpec,
  textForSelection,
} from "./review-input";
import { ocrSourceTextForSelection } from "./scan-selection";
import {
  parsePageGroups,
  parsePageRanges,
  parsePageSelection,
  retainValidPageSelection,
} from "./structural-input";

type EditorMode =
  | "accessibility"
  | "form"
  | "page"
  | "patch"
  | "review"
  | "text";
type EngineSelection = "browser" | "hosted-linux" | "local-linux";
type LandingTask = "edit" | "merge" | "unlock";
type PendingDocumentAction = "close" | "open" | null;
type Phase = "error" | "idle" | "loading" | "ready";
type SplitStrategy = DocumentSplitOptions["strategy"];
type ReviewMarkKind = "footer" | "header" | "numbers" | "watermark";
type ReviewTool =
  | "attachment"
  | "comment"
  | "free-text"
  | "highlight"
  | "image"
  | "image-transform"
  | "link"
  | "redact"
  | "shape"
  | "stamp"
  | "strikeout"
  | "underline";
type ReadingOrderGroup =
  DocumentInspection["accessibility"]["readingOrder"][number];

const SIGNATURE_POLICY_DESCRIPTION: Record<SignatureMutationPolicy, string> = {
  invalidate:
    "Saving changes can make the existing signature invalid. The signature field is not removed automatically.",
  preserve:
    "The prior signature remains valid for the original bytes; the new incremental revision is unsigned. Full rewrites stay blocked.",
  reject: "Changes are blocked until you choose a policy.",
};

const SIGNATURE_POLICY_STATUS: Record<SignatureMutationPolicy, string> = {
  invalidate: "Signature invalidation explicitly allowed",
  preserve: "Preserve the original signed revision where supported",
  reject: "Signed PDF locked against changes",
};

interface HistoryEntry {
  afterName: string;
  afterRevisionId: string;
  beforeName: string;
  beforeRevisionId: string;
  label: string;
}

interface MergeFileEntry {
  file: File;
  id: string;
}

const MAX_HISTORY_ENTRIES = 40;

interface HistoryCheckpointInput {
  after: Uint8Array<ArrayBuffer>;
  afterName: string;
  before: Uint8Array<ArrayBuffer>;
  beforeName: string;
  currentRevisionId: string | null;
  history: HistoryEntry[];
  historyIndex: number;
  label: string;
  store: DocumentHistoryStore;
}

interface HistoryCheckpointResult {
  currentRevisionId: string | null;
  entries: HistoryEntry[];
  trimmed: boolean;
}

async function recordHistoryCheckpoint({
  after,
  afterName,
  before,
  beforeName,
  currentRevisionId,
  history,
  historyIndex,
  label,
  store,
}: HistoryCheckpointInput): Promise<HistoryCheckpointResult> {
  const beforeRevisionId = currentRevisionId ?? (await store.put(before));
  const afterRevisionId = await store.put(after);
  const discardedHistory = history.slice(historyIndex + 1);
  const deleteIds = new Set(
    discardedHistory.map((entry) => entry.afterRevisionId)
  );
  const nextHistory = history.slice(0, historyIndex + 1);
  nextHistory.push({
    afterName,
    afterRevisionId,
    beforeName,
    beforeRevisionId,
    label,
  });

  const { capacityBytes, totalBytes } = store.stats();
  let projectedBytes = totalBytes;
  for (const id of deleteIds) {
    projectedBytes -= store.revisionSize(id);
  }
  let trimmed = false;
  while (
    nextHistory.length > MAX_HISTORY_ENTRIES ||
    projectedBytes > capacityBytes
  ) {
    const expired = nextHistory.shift();
    if (!expired) {
      break;
    }
    trimmed = true;
    if (!deleteIds.has(expired.beforeRevisionId)) {
      deleteIds.add(expired.beforeRevisionId);
      projectedBytes -= store.revisionSize(expired.beforeRevisionId);
    }
  }

  let retainedRevisionId: string | null = afterRevisionId;
  if (nextHistory.length === 0 && projectedBytes > capacityBytes) {
    deleteIds.add(afterRevisionId);
    retainedRevisionId = null;
    trimmed = true;
  }
  await Promise.all([...deleteIds].map((id) => store.delete(id)));

  return {
    currentRevisionId: retainedRevisionId,
    entries: nextHistory,
    trimmed,
  };
}

interface PageCanvasProps {
  engine: DocumentEngine;
  mode: EditorMode;
  onPatchRect: (rect: PdfRect | null) => void;
  onReviewRect: (rect: PdfRect | null) => void;
  onSelectRun: (run: EditableTextRun) => void;
  page: PdfPageInfo;
  patchRect: PdfRect | null;
  renderKey: number;
  reviewRect: PdfRect | null;
  runs: EditableTextRun[];
  selectedRunId: string | null;
  showTextRegions: boolean;
  zoom: number;
}

interface ThumbnailProps {
  active: boolean;
  dragEnabled: boolean;
  dragging: boolean;
  dropTarget: boolean;
  engine: DocumentEngine;
  onClick: () => void;
  onDragEnd: () => void;
  onDragEnter: () => void;
  onDragStart: (event: DragEvent<HTMLButtonElement>) => void;
  onDrop: (event: DragEvent<HTMLButtonElement>) => void;
  page: PdfPageInfo;
  renderKey: number;
}

interface PasswordRequest {
  files: File[];
  task: LandingTask;
}

interface ReviewAction {
  attachmentFile: File | null;
  expectedText: string;
  imageFile: File | null;
  imageXref: number | null;
  linkUrl: string;
  pageIndex: number;
  rect: PdfRect;
  shape: "ellipse" | "line" | "rectangle";
  stamp: "Approved" | "Confidential" | "Draft" | "Final";
  text: string;
  tool: ReviewTool;
}

const DOWNLOAD_URL_REVOKE_DELAY_MS = 10_000;
const PDF_EXTENSION_PATTERN = /\.pdf$/i;
const REVIEW_MODE_QUERY = "(max-width: 900px)";
const TEXT_RUN_NAVIGATION_KEYS = new Set<TextRunNavigationKey>([
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "End",
  "Home",
]);
const ENGINE_LABELS: Record<EngineSelection, string> = {
  browser: "Browser private",
  "hosted-linux": "Hosted Linux",
  "local-linux": "Local Linux",
};
const LANDING_TASK_COPY: Record<
  LandingTask,
  {
    action: string;
    analysisTitle: string;
    description: string;
    heading: string;
    label: string;
  }
> = {
  edit: {
    action: "Open PDF",
    analysisTitle: "Analyzing the PDF",
    description:
      "Change real text, organize pages, review content, or repair a scan.",
    heading: "Edit a PDF",
    label: "Edit",
  },
  merge: {
    action: "Choose PDFs",
    analysisTitle: "Merging PDFs",
    description:
      "Combine two or more files, then drag the page previews into the order you want.",
    heading: "Merge PDFs",
    label: "Merge",
  },
  unlock: {
    action: "Choose locked PDF",
    analysisTitle: "Unlocking the PDF",
    description:
      "Remove editing, copying, or printing restrictions. If the file cannot be opened without a password, you’ll need that password.",
    heading: "Unlock a PDF",
    label: "Unlock",
  },
};

function documentAnalysisSteps(
  task: LandingTask,
  engineSelection: EngineSelection,
  engineLabel: string
): string[] {
  if (task === "merge") {
    return [
      `Opening ${engineSelection === "browser" ? "in this browser" : `through ${engineLabel}`}`,
      "Reading every source page",
      "Combining the page trees",
      "Building the reorderable page list",
    ];
  }
  if (task === "unlock") {
    return [
      `Opening through ${engineLabel}`,
      "Inspecting document security",
      "Removing restrictions and encryption",
      "Reopening the unrestricted copy",
    ];
  }
  return [
    engineSelection === "browser"
      ? "Opening in local PDFium WASM"
      : `Opening through ${engineLabel}`,
    "Mapping page objects and fonts",
    "Classifying digital and scanned pages",
    "Building editable regions",
  ];
}
const REVIEW_TOOLS: ReadonlyArray<{
  capability: EngineCapability;
  icon: string;
  label: string;
  tool: ReviewTool;
}> = [
  {
    capability: "annotation.add",
    icon: "H",
    label: "Highlight",
    tool: "highlight",
  },
  {
    capability: "annotation.add",
    icon: "U̲",
    label: "Underline",
    tool: "underline",
  },
  {
    capability: "annotation.add",
    icon: "S̶",
    label: "Strikeout",
    tool: "strikeout",
  },
  { capability: "annotation.add", icon: "●", label: "Note", tool: "comment" },
  {
    capability: "annotation.add",
    icon: "T",
    label: "Text box",
    tool: "free-text",
  },
  { capability: "annotation.add", icon: "□", label: "Shape", tool: "shape" },
  { capability: "annotation.add", icon: "★", label: "Stamp", tool: "stamp" },
  {
    capability: "annotation.add",
    icon: "↥",
    label: "Attach",
    tool: "attachment",
  },
  { capability: "link.add", icon: "↗", label: "Link", tool: "link" },
  { capability: "image.insert", icon: "▧", label: "Image", tool: "image" },
  { capability: "redaction.apply", icon: "█", label: "Redact", tool: "redact" },
];
const REVIEW_ACTION_LABELS: Record<ReviewTool, string> = {
  attachment: "Attached file",
  comment: "Added note",
  "free-text": "Added text box",
  highlight: "Added highlight",
  image: "Inserted image",
  "image-transform": "Repositioned image",
  link: "Added link",
  redact: "Applied verified redaction",
  shape: "Added shape",
  stamp: "Added stamp",
  strikeout: "Added strikeout",
  underline: "Added underline",
};

function startingMode(
  document: LoadedPdfDocument,
  capabilities: EngineCapabilities
): EditorMode {
  if (document.pages[0]?.lane === "digital") {
    return "text";
  }
  if (
    capabilities.capabilities.includes("scan.patch") ||
    capabilities.capabilities.includes("ocr.searchable-pdf.create") ||
    capabilities.capabilities.includes("ocr.searchable-layer.add")
  ) {
    return "patch";
  }
  return "page";
}

function Icon({ children }: { children: string }) {
  return <span aria-hidden="true">{children}</span>;
}

function DerivedDownloadLink({ output }: { output: DerivedPdf }) {
  const [url, setUrl] = useState("");

  useEffect(() => {
    const objectUrl = URL.createObjectURL(
      new Blob([output.bytes], { type: "application/pdf" })
    );
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [output.bytes]);

  return (
    <a
      aria-label={`Download ${output.name}`}
      download={output.name}
      href={url}
      title={`Download ${output.name}`}
    >
      ↓
    </a>
  );
}

function rectToLabel(rect: PdfRect): string {
  return `${Math.round(rect.right - rect.left)} × ${Math.round(rect.top - rect.bottom)} pt`;
}

function numericInput(
  value: string,
  label: string,
  options: { fallback?: number; positive?: boolean } = {}
): number {
  const trimmed = value.trim();
  const parsed = trimmed ? Number(trimmed) : options.fallback;
  if (parsed === undefined || !Number.isFinite(parsed)) {
    throw new Error(`${label} must be a number`);
  }
  if (options.positive ? parsed <= 0 : parsed < 0) {
    throw new Error(
      `${label} must be ${options.positive ? "greater than zero" : "zero or greater"}`
    );
  }
  return parsed;
}

function validateReviewAction(action: ReviewAction): void {
  if (
    (action.tool === "comment" || action.tool === "free-text") &&
    !action.text
  ) {
    throw new Error("Enter the annotation text first");
  }
  if (action.tool === "image" && !action.imageFile) {
    throw new Error("Choose an image first");
  }
  if (action.tool === "attachment" && !action.attachmentFile) {
    throw new Error("Choose a file to attach first");
  }
  if (action.tool === "redact" && !action.expectedText) {
    throw new Error(
      "Confirm the selected text before applying a true redaction"
    );
  }
  if (action.tool === "image-transform" && action.imageXref === null) {
    throw new Error("Choose an existing image first");
  }
}

async function executeReviewAction(
  engine: DocumentEngine,
  action: ReviewAction
): Promise<unknown> {
  const center = {
    x: (action.rect.left + action.rect.right) / 2,
    y: (action.rect.bottom + action.rect.top) / 2,
  };
  switch (action.tool) {
    case "highlight":
    case "strikeout":
    case "underline":
      return engine.addAnnotation(action.pageIndex, {
        kind: action.tool,
        rects: [action.rect],
      });
    case "comment":
      return engine.addAnnotation(action.pageIndex, {
        kind: "comment",
        point: center,
        text: action.text,
      });
    case "free-text":
      return engine.addAnnotation(action.pageIndex, {
        kind: "free-text",
        rect: action.rect,
        text: action.text,
      });
    case "shape":
      return engine.addAnnotation(action.pageIndex, {
        kind: "shape",
        rect: action.rect,
        shape: action.shape,
      });
    case "stamp":
      return engine.addAnnotation(action.pageIndex, {
        kind: "stamp",
        rect: action.rect,
        stamp: action.stamp,
      });
    case "attachment": {
      const file = action.attachmentFile;
      if (!file) {
        throw new Error("Choose a file to attach first");
      }
      return engine.addAnnotation(action.pageIndex, {
        description: action.text || undefined,
        file: {
          bytes: new Uint8Array(await file.arrayBuffer()),
          mediaType: file.type || "application/octet-stream",
          name: file.name,
        },
        kind: "attachment",
        point: center,
      });
    }
    case "link":
      return engine.addLink(action.pageIndex, {
        kind: "uri",
        rect: action.rect,
        uri: action.linkUrl,
      });
    case "image": {
      const file = action.imageFile;
      if (!file) {
        throw new Error("Choose an image first");
      }
      return engine.insertImage(
        action.pageIndex,
        {
          bytes: new Uint8Array(await file.arrayBuffer()),
          mediaType: file.type || "application/octet-stream",
          name: file.name,
        },
        action.rect
      );
    }
    case "image-transform":
      if (action.imageXref === null) {
        throw new Error("Choose an existing image first");
      }
      return engine.transformImage(
        action.pageIndex,
        action.imageXref,
        action.rect
      );
    case "redact":
      return engine.applyRedactions(action.pageIndex, [action.rect], {
        expectedText: action.expectedText,
      });
    default:
      throw new Error("This review tool is unavailable");
  }
}

function cropPlaceholder(
  edge: "bottom" | "left" | "right" | "top",
  page: PdfPageInfo
): string {
  if (edge === "right") {
    return String(Math.round(page.width));
  }
  if (edge === "top") {
    return String(Math.round(page.height));
  }
  return "0";
}

function rotatePagesSequentially(
  engine: DocumentEngine,
  pageIndexes: number[],
  quarterTurns: number
): Promise<void> {
  return pageIndexes.reduce(
    (pending, pageIndex) =>
      pending.then(() => engine.rotatePage(pageIndex, quarterTurns)),
    Promise.resolve()
  );
}

function downloadBytes(bytes: Uint8Array<ArrayBuffer>, filename: string): void {
  downloadBlob(new Blob([bytes], { type: "application/pdf" }), filename);
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(
    () => URL.revokeObjectURL(url),
    DOWNLOAD_URL_REVOKE_DELAY_MS
  );
}

function formatMegabytes(bytes: number): string {
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function browserOcrCacheLabel(
  cache: BrowserOcrCacheInfo | null,
  selectedModelCached: boolean,
  selectedModelBytes: number
): string {
  if (!cache?.available) {
    return "Persistent model storage unavailable";
  }
  if (selectedModelCached) {
    return `${formatMegabytes(selectedModelBytes)} stored`;
  }
  return "Not stored";
}

function browserOcrCacheActionLabel(
  cache: BrowserOcrCacheInfo | null,
  selectedModelCached: boolean
): string {
  if (!cache?.available) {
    return "Unavailable";
  }
  return selectedModelCached ? "Stored" : "Store model";
}

function hasBrowserOcrControls(
  engine: DocumentEngine
): engine is DocumentEngine & BrowserOcrControls {
  return (
    "setBrowserOcrProfile" in engine &&
    typeof engine.setBrowserOcrProfile === "function"
  );
}

function blurActiveElement(): void {
  if (document.activeElement instanceof HTMLElement) {
    document.activeElement.blur();
  }
}

function processingNote(engineSelection: EngineSelection): string {
  if (engineSelection === "browser") {
    return "Stays in this browser";
  }
  return "Uses the Linux service on this device";
}

function isTailnetPreview(): boolean {
  return isTailnetHostname(globalThis.location?.hostname ?? "");
}

function formatFileSize(sizeBytes: number): string {
  if (sizeBytes < 1024) {
    return `${sizeBytes} B`;
  }
  if (sizeBytes < 1024 * 1024) {
    return `${(sizeBytes / 1024).toFixed(1)} KB`;
  }
  return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
}

function moveItem<Value>(
  items: Value[],
  fromIndex: number,
  toIndex: number
): Value[] {
  if (fromIndex === toIndex) {
    return items;
  }
  const next = [...items];
  const [moved] = next.splice(fromIndex, 1);
  if (!moved) {
    return items;
  }
  next.splice(toIndex, 0, moved);
  return next;
}

function dragSourceIndex(
  event: DragEvent<HTMLElement>,
  fallbackIndex: number | null
): number | null {
  const transferredIndex = Number.parseInt(
    event.dataTransfer.getData("text/plain"),
    10
  );
  return Number.isInteger(transferredIndex) && transferredIndex >= 0
    ? transferredIndex
    : fallbackIndex;
}

function isPasswordError(message: string): boolean {
  return (
    message.toLowerCase().includes("password protected") ||
    message.includes("(error 4)")
  );
}

function isPdfFile(file: File): boolean {
  return (
    file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")
  );
}

function validOutlineItems(
  inspection: DocumentInspection,
  pageCount: number
): OutlineItem[] {
  return inspection.bookmarks.flatMap((item) => {
    const pageIndex =
      item.destination?.page ?? Math.max(0, item.pageNumber - 1);
    if (pageIndex < 0 || pageIndex >= pageCount) {
      return [];
    }
    return [{ level: item.level, pageIndex, title: item.title }];
  });
}

function useReviewMode(): boolean {
  const [isReviewMode, setIsReviewMode] = useState(
    () => window.matchMedia(REVIEW_MODE_QUERY).matches
  );

  useEffect(() => {
    const media = window.matchMedia(REVIEW_MODE_QUERY);
    const update = () => setIsReviewMode(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  return isReviewMode;
}

function PageCanvas({
  engine,
  mode,
  onPatchRect,
  onReviewRect,
  onSelectRun,
  page,
  patchRect,
  renderKey,
  reviewRect,
  runs,
  selectedRunId,
  showTextRegions,
  zoom,
}: PageCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const [dragRect, setDragRect] = useState<{
    height: number;
    left: number;
    top: number;
    width: number;
  } | null>(null);
  const [rendering, setRendering] = useState(true);
  const displayWidth = page.width * zoom;
  const displayHeight = page.height * zoom;
  const isSelecting = mode === "form" || mode === "patch" || mode === "review";

  useEffect(() => {
    let cancelled = false;
    const revision = renderKey;
    setRendering(true);
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    engineRenderScheduler(engine)
      .render(page.index, zoom * pixelRatio, revision, "page")
      .then((rendered) => {
        if (cancelled) {
          return;
        }
        const canvas = canvasRef.current;
        if (!canvas) {
          return;
        }
        canvas.width = rendered.width;
        canvas.height = rendered.height;
        canvas.dataset.revision = String(revision);
        canvas.style.width = `${displayWidth}px`;
        canvas.style.height = `${displayHeight}px`;
        const context = canvas.getContext("2d");
        if (!context) {
          throw new Error("Canvas 2D rendering is unavailable");
        }
        context.putImageData(
          new ImageData(rendered.rgba, rendered.width, rendered.height),
          0,
          0
        );
        setRendering(false);
      })
      .catch(() => setRendering(false));
    return () => {
      cancelled = true;
    };
  }, [displayHeight, displayWidth, engine, page.index, renderKey, zoom]);

  const pointerPosition = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const bounds = event.currentTarget.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(displayWidth, event.clientX - bounds.left)),
        y: Math.max(0, Math.min(displayHeight, event.clientY - bounds.top)),
      };
    },
    [displayHeight, displayWidth]
  );

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (!isSelecting) {
        return;
      }
      event.currentTarget.setPointerCapture(event.pointerId);
      const point = pointerPosition(event);
      dragStartRef.current = point;
      setDragRect({ height: 0, left: point.x, top: point.y, width: 0 });
      if (mode === "patch") {
        onPatchRect(null);
      } else {
        onReviewRect(null);
      }
    },
    [isSelecting, mode, onPatchRect, onReviewRect, pointerPosition]
  );

  const handlePointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const start = dragStartRef.current;
      if (!(isSelecting && start)) {
        return;
      }
      const point = pointerPosition(event);
      setDragRect({
        height: Math.abs(point.y - start.y),
        left: Math.min(point.x, start.x),
        top: Math.min(point.y, start.y),
        width: Math.abs(point.x - start.x),
      });
    },
    [isSelecting, pointerPosition]
  );

  const handlePointerUp = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const start = dragStartRef.current;
      if (!(isSelecting && start)) {
        return;
      }
      const point = pointerPosition(event);
      const left = Math.min(point.x, start.x) / zoom;
      const right = Math.max(point.x, start.x) / zoom;
      const screenTop = Math.min(point.y, start.y) / zoom;
      const screenBottom = Math.max(point.y, start.y) / zoom;
      dragStartRef.current = null;
      setDragRect(null);
      if (right - left < 3 || screenBottom - screenTop < 3) {
        if (mode === "patch") {
          onPatchRect(null);
        } else {
          onReviewRect(null);
        }
        return;
      }
      const selection = {
        bottom: page.height - screenBottom,
        left,
        right,
        top: page.height - screenTop,
      };
      if (mode === "patch") {
        onPatchRect(selection);
      } else {
        onReviewRect(selection);
      }
    },
    [
      isSelecting,
      mode,
      onPatchRect,
      onReviewRect,
      page.height,
      pointerPosition,
      zoom,
    ]
  );

  return (
    <section
      aria-label={`Page ${page.index + 1} document canvas`}
      className={`page-canvas ${isSelecting ? "is-selecting" : ""} ${
        mode === "text" && showTextRegions ? "show-text-regions" : ""
      }`}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      style={{ height: displayHeight, width: displayWidth }}
    >
      <canvas ref={canvasRef}>Rendered PDF page</canvas>
      {rendering ? (
        <div aria-live="polite" className="page-rendering" role="status">
          <span aria-hidden="true" className="spinner" /> Rendering page
        </div>
      ) : null}
      {mode === "text"
        ? runs.map((run, index) => {
            const left = run.bounds.left * zoom;
            const top = (page.height - run.bounds.top) * zoom;
            return (
              <button
                aria-label={`Edit ${run.text}`}
                className={`text-hitbox ${selectedRunId === run.id ? "is-selected" : ""}`}
                data-run-index={index}
                key={run.id}
                onClick={(event) => {
                  event.stopPropagation();
                  onSelectRun(run);
                }}
                onFocus={() => onSelectRun(run)}
                onKeyDown={(event) => {
                  if (
                    !TEXT_RUN_NAVIGATION_KEYS.has(
                      event.key as TextRunNavigationKey
                    )
                  ) {
                    return;
                  }
                  event.preventDefault();
                  const nextIndex = nextTextRunIndex(
                    index,
                    runs.length,
                    event.key as TextRunNavigationKey
                  );
                  const nextRun = runs[nextIndex];
                  if (!nextRun) {
                    return;
                  }
                  onSelectRun(nextRun);
                  event.currentTarget.parentElement
                    ?.querySelector<HTMLButtonElement>(
                      `[data-run-index="${nextIndex}"]`
                    )
                    ?.focus();
                }}
                style={{
                  height: Math.max(
                    8,
                    (run.bounds.top - run.bounds.bottom) * zoom
                  ),
                  left,
                  top,
                  width: Math.max(
                    4,
                    (run.bounds.right - run.bounds.left) * zoom
                  ),
                }}
                tabIndex={
                  selectedRunId === run.id ||
                  (selectedRunId === null && index === 0)
                    ? 0
                    : -1
                }
                title={run.text}
                type="button"
              />
            );
          })
        : null}
      {patchRect ? (
        <div
          className="patch-selection"
          style={{
            height: (patchRect.top - patchRect.bottom) * zoom,
            left: patchRect.left * zoom,
            top: (page.height - patchRect.top) * zoom,
            width: (patchRect.right - patchRect.left) * zoom,
          }}
        />
      ) : null}
      {reviewRect ? (
        <div
          className="review-selection"
          style={{
            height: (reviewRect.top - reviewRect.bottom) * zoom,
            left: reviewRect.left * zoom,
            top: (page.height - reviewRect.top) * zoom,
            width: (reviewRect.right - reviewRect.left) * zoom,
          }}
        />
      ) : null}
      {dragRect ? <div className="patch-selection" style={dragRect} /> : null}
    </section>
  );
}

function Thumbnail({
  active,
  dragEnabled,
  dragging,
  dropTarget,
  engine,
  onClick,
  onDragEnd,
  onDragEnter,
  onDragStart,
  onDrop,
  page,
  renderKey,
}: ThumbnailProps) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(active);

  useEffect(() => {
    if (active) {
      setVisible(true);
    }
  }, [active]);

  useEffect(() => {
    const button = buttonRef.current;
    if (!button || visible) {
      return;
    }
    if (!("IntersectionObserver" in window)) {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "320px 0px" }
    );
    observer.observe(button);
    return () => observer.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible) {
      return;
    }
    let cancelled = false;
    const revision = renderKey;
    engineRenderScheduler(engine)
      .render(page.index, 0.22, revision, "thumbnail")
      .then((rendered) => {
        if (cancelled) {
          return;
        }
        const canvas = canvasRef.current;
        if (!canvas) {
          return;
        }
        canvas.width = rendered.width;
        canvas.height = rendered.height;
        canvas.dataset.revision = String(revision);
        const context = canvas.getContext("2d");
        context?.putImageData(
          new ImageData(rendered.rgba, rendered.width, rendered.height),
          0,
          0
        );
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [engine, page.index, renderKey, visible]);

  return (
    <button
      aria-label={`Open page ${page.index + 1}, ${page.lane === "digital" ? "editable text" : "scanned image"}`}
      className={`thumbnail ${active ? "is-active" : ""} ${dragging ? "is-dragging" : ""} ${dropTarget ? "is-drop-target" : ""}`}
      draggable={dragEnabled}
      onClick={onClick}
      onDragEnd={onDragEnd}
      onDragEnter={(event) => {
        if (dragEnabled) {
          event.preventDefault();
          onDragEnter();
        }
      }}
      onDragOver={(event) => {
        if (dragEnabled) {
          event.preventDefault();
          event.dataTransfer.dropEffect = "move";
        }
      }}
      onDragStart={onDragStart}
      onDrop={(event) => {
        if (dragEnabled) {
          event.preventDefault();
          onDrop(event);
        }
      }}
      ref={buttonRef}
      title={dragEnabled ? `Drag page ${page.index + 1} to reorder` : undefined}
      type="button"
    >
      <canvas ref={canvasRef}>Page preview</canvas>
      <span>{page.index + 1}</span>
    </button>
  );
}

type InspectedFormField = DocumentInspection["forms"][number];

interface FormFieldControlProps {
  busy: boolean;
  field: InspectedFormField;
  onFill: (xref: number, value: boolean | string, name: string) => void;
}

function FormFieldControl({ busy, field, onFill }: FormFieldControlProps) {
  const id = `form-field-${field.xref}`;
  const disabled = busy || !field.editable;
  if (field.fieldType === "CheckBox") {
    return (
      <input
        checked={field.checked}
        disabled={disabled}
        id={id}
        onChange={(event) =>
          onFill(field.xref, event.target.checked, field.fieldName)
        }
        type="checkbox"
      />
    );
  }
  if (field.fieldType === "ComboBox" || field.fieldType === "ListBox") {
    return (
      <select
        disabled={disabled}
        id={id}
        onChange={(event) =>
          onFill(field.xref, event.target.value, field.fieldName)
        }
        value={field.value}
      >
        {field.choiceValues.map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </select>
    );
  }
  if (field.fieldType === "Text") {
    return (
      <input
        defaultValue={field.password ? "" : field.value}
        disabled={disabled}
        id={id}
        maxLength={field.maxLength || undefined}
        onBlur={(event) => {
          if (
            (field.password && event.target.value) ||
            (!field.password && event.target.value !== field.value)
          ) {
            onFill(field.xref, event.target.value, field.fieldName);
          }
        }}
        placeholder={field.password ? "Set new value" : ""}
        type={field.password ? "password" : "text"}
      />
    );
  }
  if (field.fieldType === "RadioButton") {
    return (
      <button
        className="secondary-action"
        disabled={disabled || field.checked}
        id={id}
        onClick={() => onFill(field.xref, true, field.fieldName)}
        type="button"
      >
        {field.checked ? "Selected" : "Select"}
      </button>
    );
  }
  if (field.isSignature) {
    return (
      <output id={id}>
        {field.signed
          ? "Signed · validity not checked"
          : "Unsigned signature field"}
      </output>
    );
  }
  return <output id={id}>Unsupported field</output>;
}

function FormFieldRow({ busy, field, onFill }: FormFieldControlProps) {
  return (
    <label
      className={`form-field-row ${field.editable ? "" : "is-read-only"}`}
      htmlFor={`form-field-${field.xref}`}
    >
      <span>
        <b>{field.fieldLabel || field.fieldName || "Field"}</b>
        <small>
          {field.fieldName || `Object ${field.xref}`}
          {field.required ? " · required" : ""}
          {field.readOnly ? " · read only" : ""}
          {field.hasJavaScript ? " · script" : ""}
        </small>
      </span>
      <FormFieldControl busy={busy} field={field} onFill={onFill} />
    </label>
  );
}

// biome-ignore lint/complexity/noExcessiveCognitiveComplexity: This component coordinates the local editor state machine and its atomic history operations.
export function App() {
  const engineRef = useRef<DocumentEngine | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const insertInputRef = useRef<HTMLInputElement>(null);
  const mergeInputRef = useRef<HTMLInputElement>(null);
  const ocrInputRef = useRef<HTMLInputElement>(null);
  const reviewAttachmentInputRef = useRef<HTMLInputElement>(null);
  const reviewCompareInputRef = useRef<HTMLInputElement>(null);
  const reviewImageInputRef = useRef<HTMLInputElement>(null);
  const pageScrollRef = useRef<HTMLDivElement>(null);
  const pendingInsertIndexRef = useRef(0);
  const pendingImageReplacementXrefRef = useRef<number | null>(null);
  const operationGateRef = useRef(new OperationGate());
  const historyStoreRef = useRef(new DocumentHistoryStore());
  const mergeFileIdRef = useRef(0);
  const currentHistoryRevisionRef = useRef<string | null>(null);
  const isReviewMode = useReviewMode();
  const [phase, setPhase] = useState<Phase>("idle");
  const [analysisStep, setAnalysisStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [document, setDocument] = useState<LoadedPdfDocument | null>(null);
  const [activePage, setActivePage] = useState(0);
  const [runs, setRuns] = useState<EditableTextRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<EditableTextRun | null>(null);
  const [editText, setEditText] = useState("");
  const [textFitPolicy, setTextFitPolicy] =
    useState<TextFitPolicy>("wrap-frame");
  const [mode, setMode] = useState<EditorMode>("text");
  const [zoom, setZoom] = useState(1);
  const [renderKey, setRenderKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("Ready");
  const [filename, setFilename] = useState("document.pdf");
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [historyIndex, setHistoryIndex] = useState(-1);
  const [patchRect, setPatchRect] = useState<PdfRect | null>(null);
  const [patchSourceText, setPatchSourceText] = useState("");
  const [patchText, setPatchText] = useState("");
  const [ocrRecords, setOcrRecords] = useState<OcrPageRecord[]>([]);
  const [ocrLanguage, setOcrLanguage] = useState<"eng" | "fas">("eng");
  const [browserOcrTier, setBrowserOcrTier] = useState<BrowserOcrTier>("tiny");
  const [browserOcrBackend, setBrowserOcrBackend] =
    useState<BrowserOcrBackend>("wasm");
  const [browserDevice, setBrowserDevice] =
    useState<BrowserDevicePreflight | null>(null);
  const [browserOcrCache, setBrowserOcrCache] =
    useState<BrowserOcrCacheInfo | null>(null);
  const [browserOcrCacheBusy, setBrowserOcrCacheBusy] = useState(false);
  const [deleteArmedPage, setDeleteArmedPage] = useState<number | null>(null);
  const [engineSelection, setEngineSelection] =
    useState<EngineSelection>("browser");
  const [landingTask, setLandingTask] = useState<LandingTask>("edit");
  const [localEndpoint] = useState("http://127.0.0.1:8766");
  const [hostedEndpoint] = useState(() =>
    resolveHostedLinuxEndpoint(
      import.meta.env.VITE_HOSTED_LINUX_ENDPOINT ?? "",
      globalThis.location?.hostname ?? ""
    )
  );
  const [remoteUploadConsented, setRemoteUploadConsented] = useState(false);
  const [engineCapabilities, setEngineCapabilities] =
    useState<EngineCapabilities | null>(null);
  const [pageViewportWidth, setPageViewportWidth] = useState(0);
  const [pendingDocumentAction, setPendingDocumentAction] =
    useState<PendingDocumentAction>(null);
  const [organizePages, setOrganizePages] = useState("");
  const [splitStrategy, setSplitStrategy] = useState<SplitStrategy>("ranges");
  const [splitSpec, setSplitSpec] = useState("1");
  const [splitBookmarkLevel, setSplitBookmarkLevel] = useState("1");
  const [splitMaxMegabytes, setSplitMaxMegabytes] = useState("5");
  const [keepBlankPages, setKeepBlankPages] = useState(false);
  const [cropBox, setCropBox] = useState({
    bottom: "",
    left: "",
    right: "",
    top: "",
  });
  const [resizeBox, setResizeBox] = useState({ height: "", width: "" });
  const [resizeMode, setResizeMode] = useState<"fit" | "stretch">("fit");
  const [pageMargins, setPageMargins] = useState({
    bottom: "18",
    left: "18",
    right: "18",
    top: "18",
  });
  const [derivedOutputs, setDerivedOutputs] = useState<DerivedPdf[]>([]);
  const [inspection, setInspection] = useState<DocumentInspection | null>(null);
  const [reviewTool, setReviewTool] = useState<ReviewTool>("highlight");
  const [reviewRect, setReviewRect] = useState<PdfRect | null>(null);
  const [reviewText, setReviewText] = useState("");
  const [reviewUrl, setReviewUrl] = useState("");
  const [reviewExpectedText, setReviewExpectedText] = useState("");
  const [reviewShape, setReviewShape] = useState<
    "ellipse" | "line" | "rectangle"
  >("rectangle");
  const [reviewStamp, setReviewStamp] = useState<
    "Approved" | "Confidential" | "Draft" | "Final"
  >("Draft");
  const [reviewImageFile, setReviewImageFile] = useState<File | null>(null);
  const [reviewAttachmentFile, setReviewAttachmentFile] = useState<File | null>(
    null
  );
  const [reviewImageXref, setReviewImageXref] = useState<number | null>(null);
  const [metadataDraft, setMetadataDraft] = useState({
    author: "",
    keywords: "",
    subject: "",
    title: "",
  });
  const [outlineSpec, setOutlineSpec] = useState("");
  const [reviewMarkKind, setReviewMarkKind] =
    useState<ReviewMarkKind>("watermark");
  const [reviewMarkText, setReviewMarkText] = useState("DRAFT");
  const [reviewMarkPages, setReviewMarkPages] = useState("");
  const [reviewNumberPosition, setReviewNumberPosition] = useState<
    | "bottom-center"
    | "bottom-left"
    | "bottom-right"
    | "top-center"
    | "top-left"
    | "top-right"
  >("bottom-right");
  const [comparison, setComparison] = useState<DocumentComparison | null>(null);
  const [formKind, setFormKind] = useState<FormFieldInput["kind"]>("text");
  const [formName, setFormName] = useState("");
  const [formLabel, setFormLabel] = useState("");
  const [formValue, setFormValue] = useState("");
  const [formChoices, setFormChoices] = useState("Option 1\nOption 2");
  const [formChecked, setFormChecked] = useState(false);
  const [passwordRequest, setPasswordRequest] =
    useState<PasswordRequest | null>(null);
  const [documentPassword, setDocumentPassword] = useState("");
  const [mergeFiles, setMergeFiles] = useState<MergeFileEntry[]>([]);
  const [draggedMergeIndex, setDraggedMergeIndex] = useState<number | null>(
    null
  );
  const [mergeDropTarget, setMergeDropTarget] = useState<number | null>(null);
  const [draggedPageIndex, setDraggedPageIndex] = useState<number | null>(null);
  const [pageDropTarget, setPageDropTarget] = useState<number | null>(null);
  const [showTextRegions, setShowTextRegions] = useState(true);
  const [accessibilityTitle, setAccessibilityTitle] = useState("");
  const [accessibilityLanguage, setAccessibilityLanguage] = useState("");
  const [displayDocumentTitle, setDisplayDocumentTitle] = useState(false);
  const [standardProfile, setStandardProfile] =
    useState<DocumentStandardProfile>("pdfa-2b");
  const [standardValidation, setStandardValidation] =
    useState<StandardValidationReport | null>(null);
  const [signaturePolicy, setSignaturePolicy] =
    useState<SignatureMutationPolicy>("reject");

  const engine = engineRef.current;
  const passwordFile = passwordRequest?.files[0] ?? null;
  const page = document?.pages[activePage] ?? null;
  const displayZoom =
    page && isReviewMode
      ? fitPageZoom(page.width, pageViewportWidth, 32, 1)
      : zoom;
  const selectedEndpoint =
    engineSelection === "local-linux" ? localEndpoint : hostedEndpoint;
  const hostedNeedsConsent =
    engineSelection === "hosted-linux" && !isLoopbackEndpoint(hostedEndpoint);
  const engineLabel =
    engineSelection === "hosted-linux" && isTailnetPreview()
      ? "Tailnet Linux"
      : ENGINE_LABELS[engineSelection];
  const landingCopy = LANDING_TASK_COPY[landingTask];
  const analysisSteps = documentAnalysisSteps(
    landingTask,
    engineSelection,
    engineLabel
  );
  const canChoosePdf =
    engineSelection === "browser" ||
    (selectedEndpoint.trim().length > 0 &&
      (!hostedNeedsConsent || remoteUploadConsented));
  const engineConfigurationKey = `${engineSelection}:${selectedEndpoint}:${remoteUploadConsented}`;
  const browserOcrProfile =
    `ppocr-v6-${browserOcrTier}-${browserOcrBackend}` as BrowserOcrProfile;
  const browserOcrDefinition = browserOcrProfileDefinition(browserOcrProfile);
  const browserOcrModelBytes =
    browserOcrDefinition.detection.sizeBytes +
    browserOcrDefinition.recognition.sizeBytes;
  const selectedBrowserOcrCached = [
    browserOcrDefinition.detection.name,
    browserOcrDefinition.recognition.name,
  ].every((name) =>
    browserOcrCache?.entries.some(
      (entry) => entry.name === name && entry.cached
    )
  );
  const scanPagesNeedingOcr =
    document?.pages
      .filter(
        (item) =>
          item.lane === "scan" &&
          item.classification.evidence.hiddenTextCharacterCount === 0
      )
      .map((item) => item.index) ?? [];
  const browserOcrRecommendation =
    browserDevice && document && engineSelection === "browser"
      ? recommendBrowserOcrExecution({
          device: browserDevice,
          pages: scanPagesNeedingOcr.flatMap((pageIndex) => {
            const scanPage = document.pages[pageIndex];
            return scanPage ? [scanPage] : [];
          }),
          profile: browserOcrProfile,
        })
      : null;
  const supportedCapabilities = new Set(engineCapabilities?.capabilities ?? []);
  const pageAnnotations =
    inspection?.annotations.filter((item) => item.pageIndex === activePage) ??
    [];
  const pageLinks =
    inspection?.links.filter((item) => item.pageIndex === activePage) ?? [];
  const pageImages =
    inspection?.images.filter((item) =>
      item.pageIndexes.includes(activePage)
    ) ?? [];
  const pageFormFields =
    inspection?.forms.filter((item) => item.pageIndex === activePage) ?? [];
  const reviewModeAvailable = supportedCapabilities.has("document.inspect");
  const formModeAvailable = ["form.create", "form.fill", "form.flatten"].some(
    (capability) => supportedCapabilities.has(capability as EngineCapability)
  );
  const accessibilityModeAvailable = [
    "accessibility.metadata.update",
    "accessibility.reading-order.set",
    "standard.validate",
  ].some((capability) =>
    supportedCapabilities.has(capability as EngineCapability)
  );
  const structureElementsByXref = new Map(
    inspection?.accessibility.structureElements.map((item) => [
      item.xref,
      item,
    ]) ?? []
  );
  const reviewSelectionAvailable = REVIEW_TOOLS.some(({ capability }) =>
    supportedCapabilities.has(capability)
  );

  useEffect(() => {
    if (phase !== "ready") {
      return;
    }
    const element = pageScrollRef.current;
    if (!element) {
      return;
    }
    const update = () => setPageViewportWidth(element.clientWidth);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, [phase]);

  useEffect(() => {
    if (mode === "patch" && page?.lane !== "scan") {
      setMode("text");
    }
  }, [mode, page?.lane]);

  const refresh = useCallback(
    async (pageIndex: number, preferredRun?: EditableTextRun) => {
      const currentEngine = engineRef.current;
      if (!currentEngine) {
        return;
      }
      const nextDocument = currentEngine.getDocument();
      const safePage = Math.min(
        pageIndex,
        Math.max(0, nextDocument.pageCount - 1)
      );
      const [nextRuns, nextInspection] = await Promise.all([
        currentEngine.getTextRuns(safePage),
        currentEngine.getInspection(),
      ]);
      setDocument({ ...nextDocument, pages: [...nextDocument.pages] });
      setActivePage(safePage);
      setOrganizePages((current) =>
        retainValidPageSelection(current, nextDocument.pageCount)
      );
      setRuns(nextRuns);
      setInspection(nextInspection);
      setAccessibilityTitle(nextInspection.accessibility.metadataTitle);
      setAccessibilityLanguage(nextInspection.accessibility.language);
      setDisplayDocumentTitle(
        nextInspection.accessibility.displayDocumentTitle
      );
      const nextSelection = resolvePreferredRun(nextRuns, preferredRun);
      setSelectedRun(nextSelection);
      setEditText(nextSelection?.text ?? "");
      setPatchRect(null);
      setPatchSourceText("");
      setPatchText("");
      setReviewRect(null);
      setReviewExpectedText("");
      setReviewImageXref(null);
      setRenderKey((value) => value + 1);
    },
    []
  );

  const ensureEngine = useCallback(async (): Promise<DocumentEngine> => {
    if (engineRef.current) {
      return engineRef.current;
    }
    let created: DocumentEngine;
    if (engineSelection === "browser") {
      const { PdfiumWorkerDocumentEngine } = await import(
        "./engine/pdfium-worker-document-engine"
      );
      created = await PdfiumWorkerDocumentEngine.create();
    } else {
      const { LinuxServiceDocumentEngine } = await import(
        "./engine/linux-service-document-engine"
      );
      created = await LinuxServiceDocumentEngine.create({
        endpoint: selectedEndpoint,
        execution:
          engineSelection === "local-linux"
            ? "local-service"
            : "hosted-service",
        remoteUploadConsented,
      });
    }
    const capabilities = await created.getCapabilities();
    engineRef.current = created;
    setEngineCapabilities(capabilities);
    return created;
  }, [engineSelection, remoteUploadConsented, selectedEndpoint]);

  useEffect(() => {
    void engineConfigurationKey;
    engineRef.current?.dispose();
    engineRef.current = null;
    setSignaturePolicy("reject");
    setStandardValidation(null);
    setEngineCapabilities(null);
    setError(null);
  }, [engineConfigurationKey]);

  const refreshBrowserOcrCache = useCallback(async () => {
    const { browserOcrCacheInfo } = await import(
      "./ocr/browser-ocr-model-cache"
    );
    setBrowserOcrCache(await browserOcrCacheInfo());
  }, []);

  useEffect(() => {
    if (engineSelection !== "browser") {
      return;
    }
    let active = true;
    void import("./ocr/browser-device-preflight")
      .then(({ inspectBrowserDevice }) => inspectBrowserDevice())
      .then((report) => {
        if (active) {
          setBrowserDevice(report);
        }
      });
    void refreshBrowserOcrCache();
    return () => {
      active = false;
    };
  }, [engineSelection, refreshBrowserOcrCache]);

  const cacheSelectedBrowserOcrModel = useCallback(async () => {
    setBrowserOcrCacheBusy(true);
    setError(null);
    setStatus(`Verifying ${browserOcrTier} browser OCR model`);
    try {
      const { prepareBrowserOcrModels } = await import(
        "./ocr/browser-ocr-model-cache"
      );
      const prepared = await prepareBrowserOcrModels(browserOcrProfile);
      prepared.revoke();
      setBrowserOcrCache(prepared.cache);
      setStatus(
        prepared.cache.available
          ? `${browserOcrTier === "tiny" ? "Fast" : "Large"} OCR model cached on this device`
          : "OCR model verified for this session; persistent browser storage is unavailable"
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBrowserOcrCacheBusy(false);
    }
  }, [browserOcrProfile, browserOcrTier]);

  const clearBrowserOcrModels = useCallback(async () => {
    setBrowserOcrCacheBusy(true);
    setError(null);
    try {
      const { clearBrowserOcrCache } = await import(
        "./ocr/browser-ocr-model-cache"
      );
      setBrowserOcrCache(await clearBrowserOcrCache());
      setStatus("Browser OCR models removed from this device");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBrowserOcrCacheBusy(false);
    }
  }, []);

  const openFiles = useCallback(
    // biome-ignore lint/complexity/noExcessiveCognitiveComplexity: Opening coordinates engine authentication, task execution, and one atomic editor-state handoff.
    async (files: File[], task: LandingTask, password?: string) => {
      if (
        files.length === 0 ||
        files.some((candidate) => !isPdfFile(candidate))
      ) {
        setError("Choose PDF files only.");
        setPhase("error");
        return;
      }
      if (task === "merge" && files.length < 2) {
        setError("Choose at least two PDFs to merge.");
        setPhase("error");
        return;
      }
      const [file, ...additionalFiles] = files;
      if (!file) {
        return;
      }
      setPhase("loading");
      setLandingTask(task);
      setPendingDocumentAction(null);
      setError(null);
      setAnalysisStep(0);
      let openingStatus = `Opening through ${engineLabel}`;
      if (task === "merge") {
        openingStatus = `Combining ${files.length} PDFs`;
      } else if (task === "unlock") {
        openingStatus = "Removing PDF restrictions";
      }
      setStatus(openingStatus);
      setFilename(task === "merge" ? `${files.length} PDFs` : file.name);
      let passwordRetryAvailable = true;
      try {
        const bytesPromise = file.arrayBuffer();
        setAnalysisStep(1);
        const currentEngine = await ensureEngine();
        currentEngine.setSignatureMutationPolicy("reject");
        setSignaturePolicy("reject");
        setAnalysisStep(2);
        const bytes = new Uint8Array(await bytesPromise);
        let nextDocument = await currentEngine.load(bytes, file.name, {
          password,
        });
        passwordRetryAvailable = false;
        const capabilities = await currentEngine.getCapabilities();
        let outputName = file.name;
        if (task === "merge") {
          if (!capabilities.capabilities.includes("document.merge")) {
            throw new Error(
              `${capabilities.engine.name} cannot merge PDFs; choose a different engine`
            );
          }
          const inputs = await Promise.all(
            additionalFiles.map(async (additionalFile) => ({
              bytes: new Uint8Array(await additionalFile.arrayBuffer()),
              name: additionalFile.name,
            }))
          );
          outputName = `${file.name.replace(PDF_EXTENSION_PATTERN, "")}-merged.pdf`;
          await currentEngine.mergeDocuments(inputs, outputName);
          nextDocument = currentEngine.getDocument();
        } else if (task === "unlock") {
          if (!capabilities.capabilities.includes("document.unlock")) {
            throw new Error(
              "This Linux engine does not advertise PDF unlocking. Start the current Linux engine and try again."
            );
          }
          const lockedInspection = await currentEngine.getInspection();
          if (!lockedInspection.document.encrypted) {
            throw new Error("This PDF is not encrypted or restricted.");
          }
          await currentEngine.unlockDocument();
          outputName = `${file.name.replace(PDF_EXTENSION_PATTERN, "")}-unlocked.pdf`;
          nextDocument = currentEngine.getDocument();
        }
        const [nextRuns, nextInspection] = await Promise.all([
          currentEngine.getTextRuns(0),
          currentEngine.getInspection(),
        ]);
        setAnalysisStep(3);
        setDocument(nextDocument);
        setActivePage(0);
        setRuns(nextRuns);
        setInspection(nextInspection);
        setAccessibilityTitle(nextInspection.accessibility.metadataTitle);
        setAccessibilityLanguage(nextInspection.accessibility.language);
        setDisplayDocumentTitle(
          nextInspection.accessibility.displayDocumentTitle
        );
        setSelectedRun(null);
        setEditText("");
        setPatchRect(null);
        setPatchSourceText("");
        setPatchText("");
        setOcrRecords([]);
        setReviewRect(null);
        setReviewText("");
        setReviewUrl("");
        setReviewExpectedText("");
        setReviewImageFile(null);
        setReviewAttachmentFile(null);
        setReviewImageXref(null);
        setMetadataDraft({
          author: nextInspection.document.metadata.author ?? "",
          keywords: nextInspection.document.metadata.keywords ?? "",
          subject: nextInspection.document.metadata.subject ?? "",
          title: nextInspection.document.metadata.title ?? "",
        });
        const outlineItems = validOutlineItems(
          nextInspection,
          nextDocument.pageCount
        );
        setOutlineSpec(outlineSpecFromItems(outlineItems));
        setReviewMarkPages(`1-${nextDocument.pageCount}`);
        setComparison(null);
        setStandardValidation(null);
        setOcrRecords([]);
        setDeleteArmedPage(null);
        setOrganizePages("");
        setSplitSpec("1");
        setCropBox({ bottom: "", left: "", right: "", top: "" });
        setResizeBox({ height: "", width: "" });
        setDerivedOutputs([]);
        await historyStoreRef.current.clear();
        currentHistoryRevisionRef.current = null;
        setHistory([]);
        setHistoryIndex(-1);
        setPasswordRequest(null);
        setDocumentPassword("");
        setMergeFiles([]);
        setDraggedMergeIndex(null);
        setMergeDropTarget(null);
        setDraggedPageIndex(null);
        setPageDropTarget(null);
        setShowTextRegions(true);
        setFilename(outputName);
        setMode(
          task === "merge" ? "page" : startingMode(nextDocument, capabilities)
        );
        setRenderKey((value) => value + 1);
        let readyStatus = "Ready";
        if (task === "merge") {
          readyStatus = `Merged ${files.length} PDFs · drag page previews to reorder`;
        } else if (task === "unlock") {
          readyStatus = "Restrictions removed · export the unlocked copy";
        }
        setStatus(readyStatus);
        setPhase("ready");
      } catch (caught) {
        const message =
          caught instanceof Error ? caught.message : String(caught);
        if (passwordRetryAvailable && isPasswordError(message)) {
          setPasswordRequest({ files, task });
          setError(
            password === undefined ? null : "That password was not accepted."
          );
        } else {
          setPasswordRequest(null);
          setError(message);
        }
        setPhase("error");
      }
    },
    [engineLabel, ensureEngine]
  );

  const retryPasswordProtectedFile = useCallback(() => {
    if (!(passwordRequest && documentPassword)) {
      return;
    }
    void openFiles(
      passwordRequest.files,
      passwordRequest.task,
      documentPassword
    );
  }, [documentPassword, openFiles, passwordRequest]);

  const performOperation = useCallback(
    async (
      label: string,
      operation: (currentEngine: DocumentEngine) => Promise<unknown>,
      options: { outputName?: string } = {}
    ) => {
      const currentEngine = engineRef.current;
      if (!currentEngine) {
        return false;
      }
      if (busy || !operationGateRef.current.tryAcquire()) {
        setError(
          `${label} was not applied because another document change is still finishing.`
        );
        setStatus("Wait for the current change to finish");
        return false;
      }
      setBusy(true);
      setDeleteArmedPage(null);
      setError(null);
      setOcrRecords([]);
      setStandardValidation(null);
      setStatus(label);
      const beforeName = filename;
      const afterName = options.outputName ?? filename;
      let before: Uint8Array<ArrayBuffer> | undefined;
      try {
        before = await currentEngine.save();
        const operationResult = await operation(currentEngine);
        const preferredRun = operationPreferredRun(operationResult);
        const after = await currentEngine.save();
        const recordedHistory = await recordHistoryCheckpoint({
          after,
          afterName,
          before,
          beforeName,
          currentRevisionId: currentHistoryRevisionRef.current,
          history,
          historyIndex,
          label,
          store: historyStoreRef.current,
        });
        currentHistoryRevisionRef.current = recordedHistory.currentRevisionId;
        setHistory(recordedHistory.entries);
        setHistoryIndex(recordedHistory.entries.length - 1);
        setFilename(afterName);
        await refresh(activePage, preferredRun);
        setStatus(
          `${label} · ${
            recordedHistory.trimmed || recordedHistory.entries.length === 0
              ? "oldest undo checkpoint expired"
              : "saved in bounded local history"
          }`
        );
        return true;
      } catch (caught) {
        blurActiveElement();
        if (before) {
          await currentEngine.load(before, beforeName);
          setFilename(beforeName);
          await refresh(activePage);
        }
        setError(caught instanceof Error ? caught.message : String(caught));
        setStatus("Operation rolled back");
        return false;
      } finally {
        operationGateRef.current.release();
        setBusy(false);
      }
    },
    [activePage, busy, filename, history, historyIndex, refresh]
  );

  const performDerivedOperation = useCallback(
    async (
      label: string,
      operation: (currentEngine: DocumentEngine) => Promise<DerivedPdf[]>
    ) => {
      const currentEngine = engineRef.current;
      if (!currentEngine || busy) {
        return false;
      }
      setBusy(true);
      setError(null);
      setStatus(label);
      try {
        const outputs = await operation(currentEngine);
        setDerivedOutputs(outputs);
        setStatus(
          `${label} · ${outputs.length} verified PDF${outputs.length === 1 ? "" : "s"} ready to download`
        );
        return true;
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : String(caught));
        setStatus(`${label} stopped`);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [busy]
  );

  const undo = useCallback(async () => {
    const currentEngine = engineRef.current;
    const entry = history[historyIndex];
    if (!(currentEngine && entry) || busy) {
      return;
    }
    setBusy(true);
    setStandardValidation(null);
    try {
      const before = await historyStoreRef.current.get(entry.beforeRevisionId);
      await currentEngine.load(before, entry.beforeName);
      currentHistoryRevisionRef.current = entry.beforeRevisionId;
      setFilename(entry.beforeName);
      setHistoryIndex((value) => value - 1);
      setOcrRecords([]);
      await refresh(activePage);
      setStatus(`Undid ${entry.label}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Undo checkpoint unavailable");
    } finally {
      setBusy(false);
    }
  }, [activePage, busy, history, historyIndex, refresh]);

  const redo = useCallback(async () => {
    const currentEngine = engineRef.current;
    const entry = history[historyIndex + 1];
    if (!(currentEngine && entry) || busy) {
      return;
    }
    setBusy(true);
    setStandardValidation(null);
    try {
      const after = await historyStoreRef.current.get(entry.afterRevisionId);
      await currentEngine.load(after, entry.afterName);
      currentHistoryRevisionRef.current = entry.afterRevisionId;
      setFilename(entry.afterName);
      setHistoryIndex((value) => value + 1);
      setOcrRecords([]);
      await refresh(activePage);
      setStatus(`Redid ${entry.label}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Redo checkpoint unavailable");
    } finally {
      setBusy(false);
    }
  }, [activePage, busy, history, historyIndex, refresh]);

  const exportDocument = useCallback(async () => {
    const currentEngine = engineRef.current;
    if (!currentEngine || busy) {
      return;
    }
    setBusy(true);
    try {
      const bytes = await currentEngine.save();
      const stem = filename.replace(PDF_EXTENSION_PATTERN, "");
      downloadBytes(bytes, `${stem}-edited.pdf`);
      setStatus(`Exported ${stem}-edited.pdf`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Export failed");
    } finally {
      setBusy(false);
    }
  }, [busy, filename]);

  const exportOcrRecords = useCallback(() => {
    if (ocrRecords.length === 0) {
      return;
    }
    const stem = filename.replace(PDF_EXTENSION_PATTERN, "");
    const jsonl = `${ocrRecords.map((record) => JSON.stringify(record)).join("\n")}\n`;
    downloadBlob(
      new Blob([jsonl], { type: "application/x-ndjson;charset=utf-8" }),
      `${stem}-ocr.jsonl`
    );
    setStatus(`Exported ${stem}-ocr.jsonl`);
  }, [filename, ocrRecords]);

  const cancelDeleteConfirmation = useCallback(
    (pageIndex = activePage) => {
      setDeleteArmedPage(null);
      setStatus((current) => statusAfterDeleteCancellation(current, pageIndex));
    },
    [activePage]
  );

  const requestOpenDocument = useCallback(() => {
    if (phase === "ready" && historyIndex >= 0) {
      setPendingDocumentAction("open");
      return;
    }
    fileInputRef.current?.click();
  }, [historyIndex, phase]);

  const selectLandingTask = useCallback((task: LandingTask) => {
    setLandingTask(task);
    setError(null);
    setPasswordRequest(null);
    setDocumentPassword("");
    setMergeFiles([]);
    setDraggedMergeIndex(null);
    setMergeDropTarget(null);
    setPhase("idle");
    if (task === "unlock") {
      const nextEngine = defaultUnlockEngine(
        import.meta.env.VITE_HOSTED_LINUX_ENDPOINT ?? "",
        globalThis.location?.hostname ?? "",
        import.meta.env.PROD
      );
      setEngineSelection(nextEngine);
      setRemoteUploadConsented(
        nextEngine === "hosted-linux" && isTailnetPreview()
      );
    } else {
      setEngineSelection("browser");
      setRemoteUploadConsented(false);
    }
  }, []);

  const returnToLanding = useCallback(() => {
    if (historyIndex >= 0) {
      setPendingDocumentAction("close");
      return;
    }
    setPhase("idle");
  }, [historyIndex]);

  const continuePendingDocumentAction = useCallback(() => {
    const action = pendingDocumentAction;
    setPendingDocumentAction(null);
    if (action === "close") {
      setPhase("idle");
      return;
    }
    if (action === "open") {
      fileInputRef.current?.click();
    }
  }, [pendingDocumentAction]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && deleteArmedPage !== null) {
        event.preventDefault();
        cancelDeleteConfirmation();
        return;
      }
      if (!(event.ctrlKey || event.metaKey)) {
        return;
      }
      if (event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) {
          void redo();
        } else {
          void undo();
        }
      }
      if (event.key.toLowerCase() === "s") {
        event.preventDefault();
        void exportDocument();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [cancelDeleteConfirmation, deleteArmedPage, exportDocument, redo, undo]);

  useEffect(() => {
    if (!(phase === "ready" && historyIndex >= 0)) {
      return;
    }
    const guardUnsavedDocument = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", guardUnsavedDocument);
    return () =>
      window.removeEventListener("beforeunload", guardUnsavedDocument);
  }, [historyIndex, phase]);

  useEffect(
    () => () => {
      engineRef.current?.dispose();
      void historyStoreRef.current.clear();
    },
    []
  );

  const stageMergeFiles = useCallback((files: File[]) => {
    const pdfs = files.filter(isPdfFile);
    if (pdfs.length !== files.length) {
      setError("Choose PDF files only.");
      setPhase("error");
      return;
    }
    setMergeFiles((current) => [
      ...current,
      ...pdfs.map((file) => {
        const id = `merge-file-${mergeFileIdRef.current}`;
        mergeFileIdRef.current += 1;
        return { file, id };
      }),
    ]);
    setError(null);
    setPhase("idle");
  }, []);

  const removeMergeFile = useCallback((index: number) => {
    setMergeFiles((current) =>
      current.filter((_, currentIndex) => currentIndex !== index)
    );
    setError(null);
  }, []);

  const moveMergeFile = useCallback((fromIndex: number, toIndex: number) => {
    setMergeFiles((current) => moveItem(current, fromIndex, toIndex));
  }, []);

  const handleFileInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const files = [...(event.target.files ?? [])];
      if (files.length > 0) {
        if (phase === "ready") {
          void openFiles(files, "edit");
        } else if (landingTask === "merge") {
          stageMergeFiles(files);
        } else {
          void openFiles(files, landingTask);
        }
      }
      event.target.value = "";
    },
    [landingTask, openFiles, phase, stageMergeFiles]
  );

  const handleDrop = useCallback(
    (event: DragEvent<HTMLElement>) => {
      event.preventDefault();
      const files = [...event.dataTransfer.files];
      if (files.length > 0) {
        if (landingTask === "merge") {
          stageMergeFiles(files);
        } else {
          void openFiles(files, landingTask);
        }
      }
    },
    [landingTask, openFiles, stageMergeFiles]
  );

  const reportOrganizeError = useCallback((caught: unknown) => {
    setError(caught instanceof Error ? caught.message : String(caught));
    setStatus("Organize operation stopped");
  }, []);

  const selectedOrganizePageIndexes = useCallback((): number[] => {
    if (!document) {
      throw new Error("Open a PDF before selecting pages");
    }
    return parsePageSelection(
      organizePages.trim() || String(activePage + 1),
      document.pageCount
    );
  }, [activePage, document, organizePages]);

  const runSelectedMutation = useCallback(
    (
      label: string,
      operation: (
        currentEngine: DocumentEngine,
        pageIndexes: number[]
      ) => Promise<unknown>
    ) => {
      try {
        const pageIndexes = selectedOrganizePageIndexes();
        void performOperation(label, (currentEngine) =>
          operation(currentEngine, pageIndexes)
        );
      } catch (caught) {
        reportOrganizeError(caught);
      }
    },
    [performOperation, reportOrganizeError, selectedOrganizePageIndexes]
  );

  const extractSelectedPages = useCallback(() => {
    try {
      const pageIndexes = selectedOrganizePageIndexes();
      void performDerivedOperation(
        "Extracted selected pages",
        async (current) => [await current.extractPages(pageIndexes)]
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [
    performDerivedOperation,
    reportOrganizeError,
    selectedOrganizePageIndexes,
  ]);

  const requestInsertPages = useCallback((destinationIndex: number) => {
    pendingInsertIndexRef.current = destinationIndex;
    insertInputRef.current?.click();
  }, []);

  const handleInsertInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) {
        return;
      }
      const destinationIndex = pendingInsertIndexRef.current;
      void performOperation(`Inserted ${file.name}`, async (currentEngine) => {
        await currentEngine.insertPages(
          {
            bytes: new Uint8Array(await file.arrayBuffer()),
            name: file.name,
          },
          destinationIndex
        );
      });
    },
    [performOperation]
  );

  const handleMergeInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const files = [...(event.target.files ?? [])];
      event.target.value = "";
      if (files.length === 0) {
        return;
      }
      setMode("page");
      const stem = filename.replace(PDF_EXTENSION_PATTERN, "");
      const outputName = `${stem}-merged.pdf`;
      void performOperation(
        `Merged ${files.length + 1} PDFs`,
        async (currentEngine) => {
          const inputs = await Promise.all(
            files.map(async (file) => ({
              bytes: new Uint8Array(await file.arrayBuffer()),
              name: file.name,
            }))
          );
          await currentEngine.mergeDocuments(inputs, outputName);
        },
        { outputName }
      );
    },
    [filename, performOperation]
  );

  const unlockDocument = useCallback(() => {
    const stem = filename.replace(PDF_EXTENSION_PATTERN, "");
    const outputName = `${stem}-unlocked.pdf`;
    void performOperation(
      "Removed PDF password",
      (currentEngine) => currentEngine.unlockDocument(),
      { outputName }
    );
  }, [filename, performOperation]);

  const startPageDrag = useCallback(
    (event: DragEvent<HTMLButtonElement>, pageIndex: number) => {
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", String(pageIndex));
      setDraggedPageIndex(pageIndex);
      setPageDropTarget(pageIndex);
    },
    []
  );

  const finishPageDrag = useCallback(() => {
    setDraggedPageIndex(null);
    setPageDropTarget(null);
  }, []);

  const dropPageAt = useCallback(
    (event: DragEvent<HTMLButtonElement>, destinationIndex: number) => {
      const sourceIndex = dragSourceIndex(event, draggedPageIndex);
      finishPageDrag();
      if (sourceIndex === null || sourceIndex === destinationIndex) {
        return;
      }
      void performOperation(
        `Moved page ${sourceIndex + 1} to ${destinationIndex + 1}`,
        (currentEngine) => currentEngine.movePage(sourceIndex, destinationIndex)
      );
    },
    [draggedPageIndex, finishPageDrag, performOperation]
  );

  const splitToFiles = useCallback(() => {
    if (!document) {
      return;
    }
    try {
      let options: DocumentSplitOptions;
      if (splitStrategy === "ranges") {
        options = {
          ranges: parsePageRanges(splitSpec, document.pageCount),
          strategy: "ranges",
        };
      } else if (splitStrategy === "selected-pages") {
        options = {
          groups: parsePageGroups(splitSpec, document.pageCount).map(
            (pageIndexes) => ({ pageIndexes })
          ),
          strategy: "selected-pages",
        };
      } else if (splitStrategy === "bookmarks") {
        const level = numericInput(splitBookmarkLevel, "Bookmark level", {
          positive: true,
        });
        if (!Number.isInteger(level)) {
          throw new Error("Bookmark level must be a whole number");
        }
        options = { level, strategy: "bookmarks" };
      } else if (splitStrategy === "file-size") {
        const megabytes = numericInput(splitMaxMegabytes, "Maximum file size", {
          positive: true,
        });
        options = {
          maxBytes: Math.round(megabytes * 1024 * 1024),
          strategy: "file-size",
        };
      } else {
        options = {
          keepBlankPages,
          strategy: "blank-pages",
        };
      }
      void performDerivedOperation("Split document", (currentEngine) =>
        currentEngine.splitDocument(options)
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [
    document,
    keepBlankPages,
    performDerivedOperation,
    reportOrganizeError,
    splitBookmarkLevel,
    splitMaxMegabytes,
    splitSpec,
    splitStrategy,
  ]);

  const cropSelectedPages = useCallback(() => {
    if (!page) {
      return;
    }
    try {
      const rect = {
        bottom: numericInput(cropBox.bottom, "Crop bottom", { fallback: 0 }),
        left: numericInput(cropBox.left, "Crop left", { fallback: 0 }),
        right: numericInput(cropBox.right, "Crop right", {
          fallback: page.width,
        }),
        top: numericInput(cropBox.top, "Crop top", {
          fallback: page.height,
        }),
      };
      if (rect.right <= rect.left || rect.top <= rect.bottom) {
        throw new Error("The crop box must have positive width and height");
      }
      runSelectedMutation("Cropped selected pages", (current, indexes) =>
        current.cropPages(indexes, rect)
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [cropBox, page, reportOrganizeError, runSelectedMutation]);

  const resizeSelectedPages = useCallback(() => {
    if (!page) {
      return;
    }
    try {
      if (!(resizeBox.width.trim() || resizeBox.height.trim())) {
        throw new Error("Enter a new width or height before resizing");
      }
      const width = numericInput(resizeBox.width, "Page width", {
        fallback: page.width,
        positive: true,
      });
      const height = numericInput(resizeBox.height, "Page height", {
        fallback: page.height,
        positive: true,
      });
      runSelectedMutation("Resized selected pages", (current, indexes) =>
        current.resizePages(indexes, width, height, resizeMode)
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [page, reportOrganizeError, resizeBox, resizeMode, runSelectedMutation]);

  const addMarginsToSelectedPages = useCallback(() => {
    try {
      const margins = {
        bottom: numericInput(pageMargins.bottom, "Bottom margin"),
        left: numericInput(pageMargins.left, "Left margin"),
        right: numericInput(pageMargins.right, "Right margin"),
        top: numericInput(pageMargins.top, "Top margin"),
      };
      if (Object.values(margins).every((value) => value === 0)) {
        throw new Error("At least one margin must be greater than zero");
      }
      runSelectedMutation(
        "Added margins to selected pages",
        (current, indexes) => current.addPageMargins(indexes, margins)
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [pageMargins, reportOrganizeError, runSelectedMutation]);

  const reorderAllPages = useCallback(() => {
    if (!document) {
      return;
    }
    try {
      const pageIndexes = parsePageSelection(organizePages, document.pageCount);
      if (
        pageIndexes.length !== document.pageCount ||
        new Set(pageIndexes).size !== document.pageCount
      ) {
        throw new Error("Reorder must list every page exactly once");
      }
      void performOperation("Reordered all pages", (current) =>
        current.reorderPages(pageIndexes)
      );
    } catch (caught) {
      reportOrganizeError(caught);
    }
  }, [document, organizePages, performOperation, reportOrganizeError]);

  const switchPage = useCallback((index: number) => {
    const currentEngine = engineRef.current;
    if (!currentEngine) {
      return;
    }
    startTransition(() => {
      setActivePage(index);
      setSelectedRun(null);
      setEditText("");
      setPatchRect(null);
      setPatchSourceText("");
      setPatchText("");
      setReviewRect(null);
      setReviewExpectedText("");
      setReviewImageXref(null);
      setDeleteArmedPage(null);
      setStatus((current) => statusAfterDeleteCancellation(current, index));
    });
    void currentEngine.getTextRuns(index).then(setRuns);
  }, []);

  const switchEditorMode = useCallback(
    (nextMode: EditorMode) => {
      setMode(nextMode);
      if (nextMode !== "review" && nextMode !== "form") {
        setReviewRect(null);
      }
      if (nextMode !== "patch") {
        setPatchRect(null);
      }
      cancelDeleteConfirmation();
    },
    [cancelDeleteConfirmation]
  );

  const selectRun = useCallback((run: EditableTextRun) => {
    setSelectedRun(run);
    setEditText(run.text);
  }, []);

  const applyTextEdit = useCallback(() => {
    if (!(selectedRun && editText !== selectedRun.text)) {
      return;
    }
    const targetId = selectedRun.id;
    void performOperation(
      `Changed “${selectedRun.text}” to “${editText}”`,
      async (currentEngine) => {
        if (engineCapabilities?.capabilities.includes("text.reflow")) {
          return currentEngine.reflowText(targetId, editText, {
            fallbackPolicy: "compatible",
            fitPolicy: textFitPolicy,
          });
        }
        const result = await currentEngine.replaceText(targetId, editText);
        assertExactTextReplacement(editText, result.after.text);
        if (result.objectCountAfter !== result.objectCountBefore) {
          throw new Error(
            "Direct edit unexpectedly changed the page-object count"
          );
        }
        return result.after;
      }
    );
  }, [
    editText,
    engineCapabilities?.capabilities,
    performOperation,
    selectedRun,
    textFitPolicy,
  ]);

  const applyPatch = useCallback(() => {
    if (!(patchRect && patchText.trim())) {
      return;
    }
    void performOperation("Patched scanned region", (currentEngine) =>
      currentEngine.patchScanRegion(activePage, {
        rect: patchRect,
        sourceText: patchSourceText || undefined,
        text: patchText,
      })
    );
  }, [activePage, patchRect, patchSourceText, patchText, performOperation]);

  const selectPatchRect = useCallback(
    (rect: PdfRect | null) => {
      setPatchRect(rect);
      if (!rect) {
        setPatchSourceText("");
        setPatchText("");
        return;
      }
      const sourceText = page
        ? ocrSourceTextForSelection(ocrRecords, page, rect)
        : "";
      setPatchSourceText(sourceText);
      setPatchText(sourceText);
    },
    [ocrRecords, page]
  );

  const reportReviewError = useCallback((caught: unknown) => {
    setError(caught instanceof Error ? caught.message : String(caught));
    setStatus("Annotation operation stopped");
  }, []);

  const selectReviewRect = useCallback(
    (rect: PdfRect | null) => {
      setReviewRect(rect);
      setReviewExpectedText(rect ? textForSelection(runs, rect) : "");
    },
    [runs]
  );

  const applyReviewTool = useCallback(() => {
    if (!reviewRect) {
      return;
    }
    try {
      const action: ReviewAction = {
        attachmentFile: reviewAttachmentFile,
        expectedText: reviewExpectedText.trim(),
        imageFile: reviewImageFile,
        imageXref: reviewImageXref,
        linkUrl: reviewTool === "link" ? new URL(reviewUrl.trim()).href : "",
        pageIndex: activePage,
        rect: reviewRect,
        shape: reviewShape,
        stamp: reviewStamp,
        text: reviewText.trim(),
        tool: reviewTool,
      };
      validateReviewAction(action);
      void performOperation(REVIEW_ACTION_LABELS[reviewTool], (currentEngine) =>
        executeReviewAction(currentEngine, action)
      ).then((succeeded) => {
        if (succeeded) {
          setReviewText("");
          setReviewUrl("");
          setReviewExpectedText("");
          setReviewImageFile(null);
          setReviewAttachmentFile(null);
          setReviewImageXref(null);
        }
      });
    } catch (caught) {
      reportReviewError(caught);
    }
  }, [
    activePage,
    performOperation,
    reportReviewError,
    reviewAttachmentFile,
    reviewExpectedText,
    reviewImageFile,
    reviewImageXref,
    reviewRect,
    reviewShape,
    reviewStamp,
    reviewText,
    reviewTool,
    reviewUrl,
  ]);

  const handleReviewImageInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) {
        return;
      }
      if (!file.type.startsWith("image/")) {
        reportReviewError(new Error("Choose an image file"));
        return;
      }
      const replacementXref = pendingImageReplacementXrefRef.current;
      pendingImageReplacementXrefRef.current = null;
      if (replacementXref !== null) {
        void performOperation("Replaced image", async (currentEngine) =>
          currentEngine.replaceImage(activePage, replacementXref, {
            bytes: new Uint8Array(await file.arrayBuffer()),
            mediaType: file.type,
            name: file.name,
          })
        );
        return;
      }
      setReviewImageFile(file);
      setReviewTool("image");
    },
    [activePage, performOperation, reportReviewError]
  );

  const handleReviewAttachmentInput = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) {
        return;
      }
      setReviewAttachmentFile(file);
      setReviewTool("attachment");
    },
    []
  );

  const applyMetadata = useCallback(() => {
    void performOperation("Updated document metadata", (currentEngine) =>
      currentEngine.updateMetadata(metadataDraft)
    );
  }, [metadataDraft, performOperation]);

  const applyAccessibilityMetadata = useCallback(() => {
    const title = accessibilityTitle.trim();
    const language = accessibilityLanguage.trim();
    void performOperation("Updated accessibility metadata", (currentEngine) =>
      currentEngine.updateAccessibilityMetadata({
        displayDocumentTitle,
        ...(language ? { language } : {}),
        ...(title ? { title } : {}),
      })
    );
  }, [
    accessibilityLanguage,
    accessibilityTitle,
    displayDocumentTitle,
    performOperation,
  ]);

  const moveReadingOrderChild = useCallback(
    (group: ReadingOrderGroup, index: number, direction: -1 | 1) => {
      const destination = index + direction;
      if (destination < 0 || destination >= group.childXrefs.length) {
        return;
      }
      const childXrefs = [...group.childXrefs];
      const [moved] = childXrefs.splice(index, 1);
      if (moved === undefined) {
        return;
      }
      childXrefs.splice(destination, 0, moved);
      void performOperation("Updated tagged reading order", (currentEngine) =>
        currentEngine.setStructureReadingOrder(group.parentXref, childXrefs)
      );
    },
    [performOperation]
  );

  const runStandardsValidation = useCallback(async () => {
    const currentEngine = engineRef.current;
    if (!currentEngine || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    setStatus(`Validating ${standardProfile.toUpperCase()}…`);
    try {
      const result = await currentEngine.validateStandard(standardProfile);
      setStandardValidation(result);
      setStatus(
        result.compliant
          ? `${result.profileName} passed`
          : `${result.profileName} found ${result.failedRules} failed rules`
      );
    } catch (caught) {
      setStandardValidation(null);
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Standards validation stopped");
    } finally {
      setBusy(false);
    }
  }, [busy, standardProfile]);

  const applyOutline = useCallback(() => {
    if (!document) {
      return;
    }
    try {
      const items = parseOutlineSpec(outlineSpec, document.pageCount);
      void performOperation("Updated bookmarks", (currentEngine) =>
        currentEngine.setOutline(items)
      );
    } catch (caught) {
      reportReviewError(caught);
    }
  }, [document, outlineSpec, performOperation, reportReviewError]);

  const applyPageMark = useCallback(() => {
    if (!document) {
      return;
    }
    try {
      const pageIndexes = parsePageSelection(
        reviewMarkPages,
        document.pageCount
      );
      const text = reviewMarkText.trim();
      if (!text) {
        throw new Error("Enter the page-mark text first");
      }
      if (reviewMarkKind === "header" || reviewMarkKind === "footer") {
        void performOperation(`Added ${reviewMarkKind}`, (currentEngine) =>
          currentEngine.addHeaderFooter(reviewMarkKind, text, {
            pageIndexes,
          })
        );
        return;
      }
      if (reviewMarkKind === "numbers") {
        void performOperation("Added page numbers", (currentEngine) =>
          currentEngine.addPageNumbers(text, reviewNumberPosition, 1, {
            pageIndexes,
          })
        );
        return;
      }
      void performOperation("Added watermark", (currentEngine) =>
        currentEngine.addWatermark(text, {
          opacity: 0.2,
          pageIndexes,
          rotation: 45,
        })
      );
    } catch (caught) {
      reportReviewError(caught);
    }
  }, [
    document,
    performOperation,
    reportReviewError,
    reviewMarkKind,
    reviewMarkPages,
    reviewMarkText,
    reviewNumberPosition,
  ]);

  const handleReviewCompareInput = useCallback(
    async (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      const currentEngine = engineRef.current;
      if (!(file && currentEngine) || busy) {
        return;
      }
      setBusy(true);
      setError(null);
      setStatus(`Comparing with ${file.name}`);
      try {
        const result = await currentEngine.compareDocument({
          bytes: new Uint8Array(await file.arrayBuffer()),
          name: file.name,
        });
        setComparison(result);
        setStatus(
          `Compared ${result.pages.length} page${result.pages.length === 1 ? "" : "s"} · ${result.summary.changedPages} changed`
        );
      } catch (caught) {
        reportReviewError(caught);
      } finally {
        setBusy(false);
      }
    },
    [busy, reportReviewError]
  );

  const fillFormField = useCallback(
    (xref: number, value: boolean | string, name: string) => {
      void performOperation(
        `Updated ${name || "form field"}`,
        (currentEngine) => currentEngine.fillFormField(activePage, xref, value)
      );
    },
    [activePage, performOperation]
  );

  const createFormField = useCallback(() => {
    try {
      if (!reviewRect) {
        throw new Error("Drag a rectangle for the new field first");
      }
      const name = formName.trim();
      if (!name) {
        throw new Error("Enter a unique field name");
      }
      const field: FormFieldInput = {
        kind: formKind,
        label: formLabel.trim() || undefined,
        name,
        rect: reviewRect,
        value: formKind === "checkbox" ? formChecked : formValue,
      };
      if (formKind === "combobox" || formKind === "listbox") {
        field.choices = formChoices
          .split("\n")
          .map((item) => item.trim())
          .filter(Boolean);
      }
      void performOperation(`Created ${name}`, (currentEngine) =>
        currentEngine.createFormField(activePage, field)
      ).then((succeeded) => {
        if (succeeded) {
          setFormName("");
          setFormLabel("");
          setFormValue("");
          setFormChecked(false);
          setReviewRect(null);
        }
      });
    } catch (caught) {
      reportReviewError(caught);
    }
  }, [
    activePage,
    formChecked,
    formChoices,
    formKind,
    formLabel,
    formName,
    formValue,
    performOperation,
    reportReviewError,
    reviewRect,
  ]);

  const flattenFormFields = useCallback(() => {
    void performOperation("Flattened form fields", (currentEngine) =>
      currentEngine.flattenFormFields()
    );
  }, [performOperation]);

  const makeSearchable = useCallback(() => {
    if (scanPagesNeedingOcr.length === 0) {
      return;
    }
    const pageCount = scanPagesNeedingOcr.length;
    void performOperation(
      `Made ${pageCount} scan page${pageCount === 1 ? "" : "s"} searchable`,
      async (currentEngine) => {
        if (engineSelection === "browser") {
          if (!hasBrowserOcrControls(currentEngine)) {
            throw new Error(
              "The selected browser engine does not expose OCR profile controls"
            );
          }
          currentEngine.setBrowserOcrProfile(browserOcrProfile);
          setEngineCapabilities(await currentEngine.getCapabilities());
        }
        const result = await currentEngine.createSearchablePdf({
          languages: [ocrLanguage],
          pageIndexes: scanPagesNeedingOcr,
        });
        if (result.pagesApplied !== pageCount) {
          throw new Error(
            `Expected ${pageCount} searchable pages but received ${result.pagesApplied}`
          );
        }
        setOcrRecords(result.records);
        if (engineSelection === "browser") {
          await refreshBrowserOcrCache();
        }
        return result;
      }
    );
  }, [
    browserOcrProfile,
    engineSelection,
    ocrLanguage,
    performOperation,
    refreshBrowserOcrCache,
    scanPagesNeedingOcr,
  ]);

  const handleOcrInput = useCallback(
    async (event: ChangeEvent<HTMLInputElement>) => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!(file && document)) {
        return;
      }
      setError(null);
      setStatus("Validating PP-OCRv6 word boxes");
      try {
        const [{ parseOcrJsonl }, { occultaFontBytes }, text] =
          await Promise.all([
            import("./ocr/parse-jsonl"),
            import("./ocr/occulta-font"),
            file.text(),
          ]);
        const records = parseOcrJsonl(text);
        const eligibleRecords = records.filter((record) => {
          const item = document.pages[record.page_number - 1];
          return item && item.textObjectCount === 0;
        });
        if (eligibleRecords.length === 0) {
          throw new Error(
            "Every matching page already has text objects; no duplicate OCR layer was added"
          );
        }
        const words = eligibleRecords.flatMap((record) =>
          record.lines.flatMap((line) => line.words)
        );
        const wordCount = words.filter(
          (word) =>
            word.text.trim() &&
            word.bbox.right > word.bbox.left &&
            word.bbox.bottom > word.bbox.top
        ).length;
        const skippedWordCount = words.length - wordCount;
        const label = `Added ${wordCount} PP-OCRv6 word boxes${
          skippedWordCount > 0
            ? ` · skipped ${skippedWordCount} empty or invalid`
            : ""
        }`;
        await performOperation(label, async (currentEngine) => {
          const result = await currentEngine.addSearchableTextLayer(
            eligibleRecords,
            {
              glyphlessFontBytes: occultaFontBytes(),
            }
          );
          if (result.wordsInserted !== wordCount) {
            throw new Error(
              `Expected ${wordCount} OCR words but inserted ${result.wordsInserted}`
            );
          }
          setOcrRecords(eligibleRecords);
        });
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : String(caught));
        setStatus("OCR word-box import stopped");
      }
    },
    [document, performOperation]
  );

  const handleDragOver = useCallback((event: DragEvent<HTMLElement>) => {
    event.preventDefault();
  }, []);

  if (phase === "idle" || phase === "error") {
    return (
      <main className="landing">
        <header className="landing-nav">
          <a className="brand" href="/">
            <span className="brand-mark">P</span>
            <span>PDF Workbench</span>
          </a>
        </header>
        <section className="landing-workbench">
          <nav aria-label="PDF tasks" className="landing-tools">
            {(["edit", "merge", "unlock"] as const).map((task) => (
              <button
                aria-pressed={landingTask === task}
                className={landingTask === task ? "is-active" : ""}
                key={task}
                onClick={() => selectLandingTask(task)}
                type="button"
              >
                {LANDING_TASK_COPY[task].label}
              </button>
            ))}
          </nav>
          <div className="landing-task">
            <header className="landing-task-heading">
              <h1>{landingCopy.heading}</h1>
              <p>{landingCopy.description}</p>
            </header>
            {landingTask === "merge" && mergeFiles.length > 0 ? (
              <section
                aria-label="PDFs selected for merge"
                className="merge-staging"
              >
                <header className="merge-staging-heading">
                  <strong className="merge-count">
                    {mergeFiles.length} PDF{mergeFiles.length === 1 ? "" : "s"}
                  </strong>
                  <span className="merge-instruction">
                    Drag to set file order
                  </span>
                </header>
                <ol className="merge-file-list">
                  {mergeFiles.map((entry, index) => (
                    <li
                      className={`${
                        draggedMergeIndex === index ? "is-dragging" : ""
                      } ${mergeDropTarget === index ? "is-drop-target" : ""}`}
                      key={entry.id}
                    >
                      <button
                        aria-label={`Reorder ${entry.file.name}`}
                        className="merge-drag-handle"
                        draggable
                        onDragEnd={() => {
                          setDraggedMergeIndex(null);
                          setMergeDropTarget(null);
                        }}
                        onDragEnter={() => setMergeDropTarget(index)}
                        onDragOver={handleDragOver}
                        onDragStart={(event) => {
                          event.dataTransfer.effectAllowed = "move";
                          event.dataTransfer.setData(
                            "text/plain",
                            String(index)
                          );
                          setDraggedMergeIndex(index);
                          setMergeDropTarget(index);
                        }}
                        onDrop={(event) => {
                          event.preventDefault();
                          const sourceIndex = dragSourceIndex(
                            event,
                            draggedMergeIndex
                          );
                          if (sourceIndex !== null) {
                            moveMergeFile(sourceIndex, index);
                          }
                          setDraggedMergeIndex(null);
                          setMergeDropTarget(null);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "ArrowUp" && index > 0) {
                            event.preventDefault();
                            moveMergeFile(index, index - 1);
                          } else if (
                            event.key === "ArrowDown" &&
                            index < mergeFiles.length - 1
                          ) {
                            event.preventDefault();
                            moveMergeFile(index, index + 1);
                          }
                        }}
                        type="button"
                      >
                        ⠿
                      </button>
                      <span className="merge-file-number">{index + 1}</span>
                      <span className="merge-file-name">
                        <strong title={entry.file.name}>
                          {entry.file.name}
                        </strong>
                        <small>{formatFileSize(entry.file.size)}</small>
                      </span>
                      <button
                        aria-label={`Remove ${entry.file.name}`}
                        className="merge-remove"
                        onClick={() => removeMergeFile(index)}
                        type="button"
                      >
                        ×
                      </button>
                    </li>
                  ))}
                </ol>
                <footer>
                  <button
                    className="secondary-action"
                    onClick={requestOpenDocument}
                    type="button"
                  >
                    Add PDFs
                  </button>
                  <button
                    className="primary-action"
                    disabled={mergeFiles.length < 2}
                    onClick={() =>
                      void openFiles(
                        mergeFiles.map((entry) => entry.file),
                        "merge"
                      )
                    }
                    type="button"
                  >
                    Merge {mergeFiles.length} PDFs
                  </button>
                </footer>
              </section>
            ) : (
              <button
                className="drop-zone"
                disabled={!canChoosePdf}
                onClick={requestOpenDocument}
                onDragOver={handleDragOver}
                onDrop={handleDrop}
                type="button"
              >
                <span aria-hidden="true" className="drop-action-mark">
                  ↑
                </span>
                <strong>{landingCopy.action}</strong>
                <small>
                  {landingTask === "merge"
                    ? "or drop two or more here"
                    : "or drop it here"}
                </small>
              </button>
            )}
            {hostedNeedsConsent ? (
              <label className="processing-location upload-consent">
                <input
                  checked={remoteUploadConsented}
                  onChange={(event) =>
                    setRemoteUploadConsented(event.target.checked)
                  }
                  type="checkbox"
                />
                <span>Allow upload to {engineLabel}</span>
              </label>
            ) : (
              <p className="processing-location">
                <i />
                {processingNote(engineSelection)}
              </p>
            )}
            {passwordFile ? (
              <form
                className="password-unlock"
                onSubmit={(event) => {
                  event.preventDefault();
                  retryPasswordProtectedFile();
                }}
              >
                <label htmlFor="document-password">
                  <span>Password for {passwordFile.name}</span>
                  <input
                    autoComplete="current-password"
                    autoFocus
                    id="document-password"
                    onChange={(event) =>
                      setDocumentPassword(event.target.value)
                    }
                    type="password"
                    value={documentPassword}
                  />
                </label>
                <div>
                  <button
                    className="primary-action"
                    disabled={!documentPassword}
                    type="submit"
                  >
                    {passwordRequest?.task === "unlock" ? "Unlock" : "Open"}
                  </button>
                  <button
                    className="secondary-action"
                    onClick={() => {
                      setPasswordRequest(null);
                      setDocumentPassword("");
                      setError(null);
                      setPhase("idle");
                    }}
                    type="button"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : null}
            {error ? (
              <div className="landing-error" role="alert">
                {error}
              </div>
            ) : null}
          </div>
        </section>
        <input
          accept="application/pdf,.pdf"
          aria-hidden="true"
          className="visually-hidden"
          multiple={landingTask === "merge"}
          onChange={handleFileInput}
          ref={fileInputRef}
          tabIndex={-1}
          type="file"
        />
      </main>
    );
  }

  if (phase === "loading") {
    return (
      <main className="analysis-screen">
        <section aria-labelledby="analysis-title" className="analysis-ledger">
          {engineSelection === "browser" ? null : (
            <span className="analysis-engine">
              <i /> {engineLabel}
            </span>
          )}
          <h1 id="analysis-title">{landingCopy.analysisTitle}</h1>
          <p className="analysis-file">{filename}</p>
          <progress
            aria-label="Document analysis progress"
            max={analysisSteps.length}
            value={analysisStep + 1}
          />
          <div
            aria-atomic="true"
            aria-live="polite"
            className="analysis-current"
          >
            <span aria-hidden="true" className="spinner" />
            <span>{analysisSteps[analysisStep]}</span>
          </div>
        </section>
      </main>
    );
  }

  if (!(document && engine && page)) {
    return null;
  }

  return (
    <main
      className={`editor-shell ${
        document.pageCount === 1 ? "single-page" : ""
      }`}
    >
      <header className="editor-topbar">
        <button
          aria-label="Close document and return to the start"
          className="brand compact"
          onClick={returnToLanding}
          type="button"
        >
          <span className="brand-mark">P</span>
          <span className="brand-label">PDF Workbench</span>
        </button>
        <div className="document-title">
          <strong title={filename}>{filename}</strong>
          <span>
            {document.pageCount} page{document.pageCount === 1 ? "" : "s"} ·{" "}
            {document.lane}
          </span>
        </div>
        <div className="top-actions">
          {engineSelection === "browser" ? null : (
            <span className="local-badge">
              <i /> {engineLabel}
            </span>
          )}
          <button
            aria-label="Undo last document change"
            className="history-action"
            disabled={historyIndex < 0 || busy}
            onClick={() => void undo()}
            title="Undo"
            type="button"
          >
            ↶
          </button>
          <button
            aria-label="Redo last document change"
            className="history-action"
            disabled={historyIndex >= history.length - 1 || busy}
            onClick={() => void redo()}
            title="Redo"
            type="button"
          >
            ↷
          </button>
          <button
            aria-label="Export PDF"
            className="export-button"
            disabled={busy}
            onClick={() => void exportDocument()}
            type="button"
          >
            <Icon>↓</Icon>
            <span className="export-label">Export</span>
          </button>
        </div>
      </header>

      <nav aria-label="Mobile document preview" className="review-toolbar">
        <button
          aria-label="Previous page"
          disabled={activePage === 0}
          onClick={() => switchPage(activePage - 1)}
          type="button"
        >
          ←
        </button>
        <span aria-live="polite" className="review-position">
          <strong>
            Page {activePage + 1} of {document.pageCount}
          </strong>
          <small>Preview mode · edit on desktop</small>
        </span>
        <button
          aria-label="Next page"
          disabled={activePage === document.pageCount - 1}
          onClick={() => switchPage(activePage + 1)}
          type="button"
        >
          →
        </button>
      </nav>

      <nav aria-label="Editing tools" className="tool-rail">
        <button
          aria-label="Edit"
          aria-pressed={mode === "text"}
          className={mode === "text" ? "is-active" : ""}
          onClick={() => switchEditorMode("text")}
          type="button"
        >
          <Icon>𝑇</Icon>
          <span>Edit</span>
        </button>
        <button
          aria-pressed={mode === "page"}
          className={mode === "page" ? "is-active" : ""}
          onClick={() => switchEditorMode("page")}
          type="button"
        >
          <Icon>▤</Icon>
          <span>Organize</span>
        </button>
        {supportedCapabilities.has("document.merge") ? (
          <button
            aria-label="Merge another PDF"
            disabled={busy}
            onClick={() => mergeInputRef.current?.click()}
            type="button"
          >
            <Icon>M</Icon>
            <span>Merge</span>
          </button>
        ) : null}
        {inspection?.document.encrypted &&
        supportedCapabilities.has("document.unlock") ? (
          <button
            aria-label="Remove PDF password"
            disabled={busy}
            onClick={unlockDocument}
            type="button"
          >
            <Icon>U</Icon>
            <span>Unlock</span>
          </button>
        ) : null}
        {reviewModeAvailable ? (
          <button
            aria-label="Annotate"
            aria-pressed={mode === "review"}
            className={mode === "review" ? "is-active" : ""}
            onClick={() => switchEditorMode("review")}
            type="button"
          >
            <Icon>◒</Icon>
            <span>Annotate</span>
          </button>
        ) : null}
        {formModeAvailable ? (
          <button
            aria-label="Forms"
            aria-pressed={mode === "form"}
            className={mode === "form" ? "is-active" : ""}
            onClick={() => switchEditorMode("form")}
            type="button"
          >
            <Icon>☑</Icon>
            <span>Forms</span>
          </button>
        ) : null}
        {accessibilityModeAvailable ? (
          <button
            aria-label="Accessibility"
            aria-pressed={mode === "accessibility"}
            className={mode === "accessibility" ? "is-active" : ""}
            onClick={() => switchEditorMode("accessibility")}
            type="button"
          >
            <Icon>A</Icon>
            <span>Accessibility</span>
          </button>
        ) : null}
        {page.lane === "scan" ? (
          <button
            aria-label="Scan"
            aria-pressed={mode === "patch"}
            className={mode === "patch" ? "is-active" : ""}
            disabled={
              !engineCapabilities?.capabilities.some((capability) =>
                [
                  "ocr.searchable-layer.add",
                  "ocr.searchable-pdf.create",
                  "scan.patch",
                ].includes(capability)
              )
            }
            onClick={() => switchEditorMode("patch")}
            type="button"
          >
            <Icon>▧</Icon>
            <span>Scan</span>
          </button>
        ) : null}
        <div className="rail-spacer" />
        <button onClick={requestOpenDocument} type="button">
          <Icon>＋</Icon>
          <span>Open</span>
        </button>
      </nav>

      {document.pageCount > 1 ? (
        <aside aria-label="Document pages" className="page-sidebar">
          <div className="thumbnail-list">
            {document.pages.map((item) => (
              <Thumbnail
                active={item.index === activePage}
                dragEnabled={
                  mode === "page" &&
                  supportedCapabilities.has("page.move") &&
                  !busy
                }
                dragging={draggedPageIndex === item.index}
                dropTarget={
                  draggedPageIndex !== null && pageDropTarget === item.index
                }
                engine={engine}
                key={`${item.index}-${renderKey}`}
                onClick={() => switchPage(item.index)}
                onDragEnd={finishPageDrag}
                onDragEnter={() => setPageDropTarget(item.index)}
                onDragStart={(event) => startPageDrag(event, item.index)}
                onDrop={(event) => dropPageAt(event, item.index)}
                page={item}
                renderKey={renderKey}
              />
            ))}
          </div>
        </aside>
      ) : null}

      <section aria-label="Document stage" className="document-stage">
        <div className="stage-toolbar">
          {document.pageCount > 1 ? (
            <span>
              Page {activePage + 1} of {document.pageCount}
            </span>
          ) : null}
          <div className="stage-actions">
            {mode === "text" && runs.length > 0 ? (
              <button
                aria-pressed={showTextRegions}
                className={`text-region-toggle ${
                  showTextRegions ? "is-active" : ""
                }`}
                onClick={() => setShowTextRegions((current) => !current)}
                type="button"
              >
                <span aria-hidden="true">▦</span>
                Text regions
              </button>
            ) : null}
            <div className="zoom-control">
              <button
                aria-label="Zoom out"
                onClick={() => setZoom((value) => Math.max(0.6, value - 0.1))}
                type="button"
              >
                −
              </button>
              <span>{Math.round(zoom * 100)}%</span>
              <button
                aria-label="Zoom in"
                onClick={() => setZoom((value) => Math.min(2, value + 0.1))}
                type="button"
              >
                ＋
              </button>
            </div>
          </div>
        </div>
        <div className="page-scroll" ref={pageScrollRef}>
          <PageCanvas
            engine={engine}
            mode={
              isReviewMode ||
              (mode === "patch" &&
                !engineCapabilities?.capabilities.includes("scan.patch")) ||
              (mode === "form" &&
                !engineCapabilities?.capabilities.includes("form.create")) ||
              (mode === "review" && !reviewSelectionAvailable)
                ? "page"
                : mode
            }
            onPatchRect={selectPatchRect}
            onReviewRect={selectReviewRect}
            onSelectRun={selectRun}
            page={page}
            patchRect={isReviewMode ? null : patchRect}
            renderKey={renderKey}
            reviewRect={isReviewMode ? null : reviewRect}
            runs={runs}
            selectedRunId={selectedRun?.id ?? null}
            showTextRegions={showTextRegions}
            zoom={displayZoom}
          />
        </div>
        <div
          aria-atomic="true"
          aria-live="polite"
          className="status-bar"
          role="status"
        >
          <span className={busy ? "is-busy" : ""}>
            <i /> {busy ? "Working locally…" : status}
          </span>
        </div>
      </section>

      <aside aria-label="Editing inspector" className="inspector">
        {(inspection?.document.signatureCount ?? 0) > 0 ? (
          <section
            aria-label="Digital signature editing policy"
            className="signature-guard"
          >
            <div className="signature-guard-heading">
              <strong>Signed PDF</strong>
              <span>
                {inspection?.document.signatureCount} detected · not verified
              </span>
            </div>
            <label htmlFor="signature-policy">
              <span>Editing policy</span>
              <select
                id="signature-policy"
                onChange={(event) => {
                  const nextPolicy = event.target
                    .value as SignatureMutationPolicy;
                  engine.setSignatureMutationPolicy(nextPolicy);
                  setSignaturePolicy(nextPolicy);
                  setError(null);
                  setStatus(SIGNATURE_POLICY_STATUS[nextPolicy]);
                }}
                value={signaturePolicy}
              >
                <option value="reject">Locked</option>
                <option
                  disabled={engineSelection === "browser"}
                  value="preserve"
                >
                  Preserve signed revision
                </option>
                <option value="invalidate">Allow invalidation</option>
              </select>
            </label>
            <p>{SIGNATURE_POLICY_DESCRIPTION[signaturePolicy]}</p>
            {engineSelection === "browser" ? (
              <small>
                The browser detects signature containers but cannot verify or
                preserve them. Use a Linux engine for cryptographic checks.
              </small>
            ) : null}
          </section>
        ) : null}
        {mode === "text" && !selectedRun ? (
          <div className="edit-guidance inspector-body">
            <strong>
              {runs.length > 0 ? "Select text" : "No editable text"}
            </strong>
            <p>
              {runs.length > 0
                ? "Click an outlined text region on the page. Its content and fit controls will appear here."
                : "This page has no directly editable text objects. Use Scan for an image-only page."}
            </p>
          </div>
        ) : null}
        {mode === "text" && selectedRun ? (
          <div className="inspector-body">
            <label htmlFor="replacement-text">Content</label>
            <textarea
              id="replacement-text"
              onChange={(event) => setEditText(event.target.value)}
              onKeyDown={(event: ReactKeyboardEvent<HTMLTextAreaElement>) => {
                if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
                  applyTextEdit();
                }
              }}
              rows={4}
              value={editText}
            />
            {engineCapabilities?.capabilities.includes("text.reflow") ? (
              <div className="fit-policy">
                <label htmlFor="text-fit-policy">Fit</label>
                <select
                  id="text-fit-policy"
                  onChange={(event) =>
                    setTextFitPolicy(event.target.value as TextFitPolicy)
                  }
                  value={textFitPolicy}
                >
                  <option value="wrap-frame">Wrap</option>
                  <option value="preserve-size">Keep size</option>
                  <option value="adjust-tracking">Tighten spacing</option>
                  <option value="reduce-size">Reduce size</option>
                  <option value="expand-frame">Expand area</option>
                  <option value="allow-overflow">Allow overflow</option>
                </select>
              </div>
            ) : null}
            <button
              className="primary-action"
              disabled={
                busy || editText === selectedRun.text || editText.length === 0
              }
              onClick={applyTextEdit}
              type="button"
            >
              Apply
            </button>
            <dl className="object-details">
              <div>
                <dt>Object</dt>
                <dd>{selectedRun.id}</dd>
              </div>
              <div>
                <dt>Font</dt>
                <dd>
                  {selectedRun.fontName || selectedRun.fontFamily || "Unknown"}
                </dd>
              </div>
              <div>
                <dt>Size</dt>
                <dd>{selectedRun.fontSize.toFixed(1)} pt</dd>
              </div>
              <div>
                <dt>Bounds</dt>
                <dd>{rectToLabel(selectedRun.bounds)}</dd>
              </div>
            </dl>
          </div>
        ) : null}

        {mode === "form" ? (
          <div className="form-inspector inspector-body">
            {inspection?.document.xfa ? (
              <div className="form-warning" role="alert">
                <strong>XFA form</strong>
                <span>
                  Detected, but not altered. XFA requires a separate engine.
                </span>
              </div>
            ) : null}

            <section className="form-section">
              <div className="form-section-heading">
                <strong>Fields</strong>
                <span>{pageFormFields.length} on this page</span>
              </div>
              <div className="form-field-list">
                {pageFormFields.map((field) => (
                  <FormFieldRow
                    busy={busy}
                    field={field}
                    key={field.xref}
                    onFill={fillFormField}
                  />
                ))}
                {pageFormFields.length === 0 ? (
                  <span className="review-empty">No fields on this page.</span>
                ) : null}
              </div>
            </section>

            {!inspection?.document.xfa &&
            supportedCapabilities.has("form.create") ? (
              <details
                className="form-create"
                open={pageFormFields.length === 0}
              >
                <summary>Create field</summary>
                <div>
                  <p>Drag on the page, then define the field.</p>
                  <label htmlFor="new-form-kind">
                    <span>Type</span>
                    <select
                      id="new-form-kind"
                      onChange={(event) =>
                        setFormKind(
                          event.target.value as FormFieldInput["kind"]
                        )
                      }
                      value={formKind}
                    >
                      <option value="text">Text</option>
                      <option value="checkbox">Checkbox</option>
                      <option value="combobox">Dropdown</option>
                      <option value="listbox">List</option>
                    </select>
                  </label>
                  <label htmlFor="new-form-name">
                    <span>Name</span>
                    <input
                      id="new-form-name"
                      onChange={(event) => setFormName(event.target.value)}
                      placeholder="customer_name"
                      type="text"
                      value={formName}
                    />
                  </label>
                  <label htmlFor="new-form-label">
                    <span>Label</span>
                    <input
                      id="new-form-label"
                      onChange={(event) => setFormLabel(event.target.value)}
                      placeholder="Customer name"
                      type="text"
                      value={formLabel}
                    />
                  </label>
                  {formKind === "checkbox" ? (
                    <label className="checkbox-row" htmlFor="new-form-checked">
                      <input
                        checked={formChecked}
                        id="new-form-checked"
                        onChange={(event) =>
                          setFormChecked(event.target.checked)
                        }
                        type="checkbox"
                      />
                      <span>Initially checked</span>
                    </label>
                  ) : (
                    <label htmlFor="new-form-value">
                      <span>Initial value</span>
                      <input
                        id="new-form-value"
                        onChange={(event) => setFormValue(event.target.value)}
                        type="text"
                        value={formValue}
                      />
                    </label>
                  )}
                  {formKind === "combobox" || formKind === "listbox" ? (
                    <label htmlFor="new-form-choices">
                      <span>Choices</span>
                      <textarea
                        id="new-form-choices"
                        onChange={(event) => setFormChoices(event.target.value)}
                        rows={4}
                        value={formChoices}
                      />
                      <small className="field-help">One choice per line.</small>
                    </label>
                  ) : null}
                  <small className="field-help">
                    {reviewRect ? rectToLabel(reviewRect) : "No area selected"}
                  </small>
                  <button
                    className="primary-action"
                    disabled={busy || !reviewRect || !formName.trim()}
                    onClick={createFormField}
                    type="button"
                  >
                    Create field
                  </button>
                </div>
              </details>
            ) : null}

            {!inspection?.document.xfa &&
            inspection &&
            inspection.forms.length > 0 &&
            supportedCapabilities.has("form.flatten") ? (
              <section className="form-flatten">
                <strong>Make values permanent</strong>
                <span>
                  Flatten removes every interactive field. Undo remains
                  available in this session.
                </span>
                <button
                  className="secondary-action"
                  disabled={busy}
                  onClick={flattenFormFields}
                  type="button"
                >
                  Flatten {inspection.forms.length} field
                  {inspection.forms.length === 1 ? "" : "s"}
                </button>
              </section>
            ) : null}
          </div>
        ) : null}

        {mode === "accessibility" ? (
          <div className="accessibility-inspector inspector-body">
            <section className="accessibility-summary">
              <div className="accessibility-heading">
                <strong>Accessibility</strong>
                <span>
                  {inspection?.accessibility.tagged ? "Tagged" : "Untagged"}
                </span>
              </div>
              <p>
                {inspection?.accessibility.tagged
                  ? `${inspection.accessibility.structureElements.length} structure elements detected. Roles and order still require human review.`
                  : "No structure tree was found. Metadata can be added, but this tool will not invent semantic tags."}
              </p>
              {inspection?.accessibility.markInfoSuspects ? (
                <small className="accessibility-issue">
                  The PDF marks its tag structure as suspect.
                </small>
              ) : null}
              {inspection?.accessibility.tagged &&
              !inspection.accessibility.markInfoMarked ? (
                <small className="accessibility-issue">
                  A tag tree exists, but the catalog does not mark the document
                  as tagged. Saving metadata repairs that flag.
                </small>
              ) : null}
            </section>

            <section className="accessibility-metadata">
              <div className="accessibility-heading">
                <strong>Document identity</strong>
                <span>PDF/UA foundations</span>
              </div>
              <label htmlFor="accessibility-title">
                <span>Title</span>
                <input
                  id="accessibility-title"
                  onChange={(event) =>
                    setAccessibilityTitle(event.target.value)
                  }
                  placeholder="Document title"
                  type="text"
                  value={accessibilityTitle}
                />
              </label>
              <label htmlFor="accessibility-language">
                <span>Language</span>
                <input
                  id="accessibility-language"
                  onChange={(event) =>
                    setAccessibilityLanguage(event.target.value)
                  }
                  placeholder="en-US"
                  spellCheck={false}
                  type="text"
                  value={accessibilityLanguage}
                />
              </label>
              <label
                className="accessibility-checkbox"
                htmlFor="display-document-title"
              >
                <input
                  checked={displayDocumentTitle}
                  id="display-document-title"
                  onChange={(event) =>
                    setDisplayDocumentTitle(event.target.checked)
                  }
                  type="checkbox"
                />
                <span>Show the document title in reader windows</span>
              </label>
              <button
                className="primary-action"
                disabled={
                  busy ||
                  !(accessibilityTitle.trim() || accessibilityLanguage.trim())
                }
                onClick={applyAccessibilityMetadata}
                type="button"
              >
                Save metadata
              </button>
            </section>

            <section className="accessibility-order">
              <div className="accessibility-heading">
                <strong>Reading order</strong>
                <span>Tag tree</span>
              </div>
              {inspection?.accessibility.tagged ? null : (
                <p className="review-empty">
                  Reading order requires an existing tag tree.
                </p>
              )}
              {inspection?.accessibility.readingOrder
                .filter((group) => group.childXrefs.length > 1)
                .map((group) => (
                  <div className="reading-order-group" key={group.parentXref}>
                    <div className="reading-order-parent">
                      <b>{group.parentRole}</b>
                      <small>Object {group.parentXref}</small>
                    </div>
                    {group.childXrefs.map((xref, index) => {
                      const element = structureElementsByXref.get(xref);
                      const description =
                        element?.title ||
                        element?.actualText ||
                        element?.alternateText ||
                        `Object ${xref}`;
                      return (
                        <div className="reading-order-row" key={xref}>
                          <span className="reading-order-description">
                            <b>{element?.role ?? "Unknown"}</b>
                            <small title={description}>{description}</small>
                          </span>
                          <span className="reading-order-actions">
                            <button
                              aria-label={`Move ${description} earlier`}
                              disabled={busy || !group.editable || index === 0}
                              onClick={() =>
                                moveReadingOrderChild(group, index, -1)
                              }
                              type="button"
                            >
                              ↑
                            </button>
                            <button
                              aria-label={`Move ${description} later`}
                              disabled={
                                busy ||
                                !group.editable ||
                                index === group.childXrefs.length - 1
                              }
                              onClick={() =>
                                moveReadingOrderChild(group, index, 1)
                              }
                              type="button"
                            >
                              ↓
                            </button>
                          </span>
                        </div>
                      );
                    })}
                    {group.editable ? null : (
                      <small className="accessibility-issue">
                        This parent mixes structure elements with marked
                        content. Reordering is locked.
                      </small>
                    )}
                  </div>
                ))}
              {inspection?.accessibility.tagged &&
              inspection.accessibility.readingOrder.every(
                (group) => group.childXrefs.length < 2
              ) ? (
                <p className="review-empty">
                  No sibling tag groups are available to reorder.
                </p>
              ) : null}
            </section>

            {supportedCapabilities.has("standard.validate") ? (
              <section className="accessibility-standards">
                <div className="accessibility-heading">
                  <strong>Standards</strong>
                  <span>veraPDF</span>
                </div>
                <label htmlFor="standard-profile">
                  <span>Profile</span>
                  <select
                    id="standard-profile"
                    onChange={(event) => {
                      setStandardProfile(
                        event.target.value as DocumentStandardProfile
                      );
                      setStandardValidation(null);
                    }}
                    value={standardProfile}
                  >
                    <option value="pdfa-1b">PDF/A-1b</option>
                    <option value="pdfa-2b">PDF/A-2b</option>
                    <option value="pdfa-2u">PDF/A-2u</option>
                    <option value="pdfa-3b">PDF/A-3b</option>
                    <option value="pdfa-3u">PDF/A-3u</option>
                    <option value="pdfa-4">PDF/A-4</option>
                    <option value="pdfua-1">PDF/UA-1</option>
                    <option value="pdfua-2">PDF/UA-2</option>
                  </select>
                </label>
                <button
                  className="secondary-action"
                  disabled={busy}
                  onClick={() => void runStandardsValidation()}
                  type="button"
                >
                  Validate current PDF
                </button>
                {standardValidation ? (
                  <output
                    className={`standards-result ${
                      standardValidation.compliant ? "is-pass" : "is-fail"
                    }`}
                  >
                    <strong>
                      {standardValidation.compliant
                        ? "Conforms"
                        : "Does not conform"}
                    </strong>
                    <span>
                      {standardValidation.passedRules} rules passed
                      {standardValidation.failedRules
                        ? ` · ${standardValidation.failedRules} failed`
                        : ""}
                    </span>
                    {standardValidation.failures.length > 0 ? (
                      <ol>
                        {standardValidation.failures
                          .slice(0, 3)
                          .map((failure) => (
                            <li key={`${failure.clause}-${failure.testNumber}`}>
                              <b>
                                {failure.clause}-{failure.testNumber}
                              </b>
                              <span>{failure.description}</span>
                            </li>
                          ))}
                      </ol>
                    ) : null}
                    <small>
                      {standardValidation.validator.name}{" "}
                      {standardValidation.validator.version} ·{" "}
                      {Math.round(standardValidation.durationMs)} ms
                    </small>
                  </output>
                ) : null}
                <p className="standards-note">
                  Validation never rewrites the file. Automatic conversion is
                  withheld because measured PDF/A rewrites removed forms,
                  signatures, or tags on real fixtures.
                </p>
              </section>
            ) : null}
          </div>
        ) : null}

        {mode === "review" ? (
          <div className="inspector-body review-inspector">
            <section className="review-section review-current-tool">
              <div className="organize-heading">
                <strong>Annotate</strong>
                <span>
                  {pageAnnotations.length + pageLinks.length} item
                  {pageAnnotations.length + pageLinks.length === 1 ? "" : "s"}
                </span>
              </div>
              {reviewSelectionAvailable ? (
                <>
                  <div
                    aria-label="Annotation tools"
                    className="review-tools"
                    role="toolbar"
                  >
                    {REVIEW_TOOLS.filter(({ capability }) =>
                      supportedCapabilities.has(capability)
                    ).map((tool) => (
                      <button
                        aria-label={tool.label}
                        aria-pressed={reviewTool === tool.tool}
                        className={reviewTool === tool.tool ? "is-active" : ""}
                        key={tool.tool}
                        onClick={() => {
                          setReviewTool(tool.tool);
                          setReviewImageXref(null);
                        }}
                        title={tool.label}
                        type="button"
                      >
                        {tool.icon}
                      </button>
                    ))}
                  </div>
                  <p className="review-instruction">
                    {reviewTool === "image-transform"
                      ? "Drag a new image area."
                      : "Drag an area on the page."}
                    <span>
                      {reviewRect ? rectToLabel(reviewRect) : "No selection"}
                    </span>
                  </p>

                  {reviewTool === "comment" ||
                  reviewTool === "free-text" ||
                  reviewTool === "attachment" ? (
                    <label htmlFor="review-text">
                      {reviewTool === "attachment" ? "Description" : "Content"}
                    </label>
                  ) : null}
                  {reviewTool === "comment" ||
                  reviewTool === "free-text" ||
                  reviewTool === "attachment" ? (
                    <textarea
                      id="review-text"
                      onChange={(event) => setReviewText(event.target.value)}
                      placeholder={
                        reviewTool === "attachment"
                          ? "Optional description"
                          : "Write a note…"
                      }
                      rows={3}
                      value={reviewText}
                    />
                  ) : null}
                  {reviewTool === "link" ? (
                    <label htmlFor="review-url">Address</label>
                  ) : null}
                  {reviewTool === "link" ? (
                    <input
                      id="review-url"
                      inputMode="url"
                      onChange={(event) => setReviewUrl(event.target.value)}
                      placeholder="https://example.com"
                      type="url"
                      value={reviewUrl}
                    />
                  ) : null}
                  {reviewTool === "shape" ? (
                    <label className="field-row" htmlFor="review-shape">
                      <span>Shape</span>
                      <select
                        id="review-shape"
                        onChange={(event) =>
                          setReviewShape(
                            event.target.value as
                              | "ellipse"
                              | "line"
                              | "rectangle"
                          )
                        }
                        value={reviewShape}
                      >
                        <option value="rectangle">Rectangle</option>
                        <option value="ellipse">Ellipse</option>
                        <option value="line">Line</option>
                      </select>
                    </label>
                  ) : null}
                  {reviewTool === "stamp" ? (
                    <label className="field-row" htmlFor="review-stamp">
                      <span>Stamp</span>
                      <select
                        id="review-stamp"
                        onChange={(event) =>
                          setReviewStamp(
                            event.target.value as
                              | "Approved"
                              | "Confidential"
                              | "Draft"
                              | "Final"
                          )
                        }
                        value={reviewStamp}
                      >
                        <option value="Draft">Draft</option>
                        <option value="Approved">Approved</option>
                        <option value="Final">Final</option>
                        <option value="Confidential">Confidential</option>
                      </select>
                    </label>
                  ) : null}
                  {reviewTool === "redact" ? (
                    <>
                      <label htmlFor="redaction-text">Text to remove</label>
                      <input
                        id="redaction-text"
                        onChange={(event) =>
                          setReviewExpectedText(event.target.value)
                        }
                        placeholder="Select text on the page"
                        type="text"
                        value={reviewExpectedText}
                      />
                      <small className="field-help">
                        The saved PDF is checked for recoverable copies.
                      </small>
                    </>
                  ) : null}
                  {reviewTool === "image" ? (
                    <button
                      className="secondary-action"
                      onClick={() => {
                        pendingImageReplacementXrefRef.current = null;
                        reviewImageInputRef.current?.click();
                      }}
                      type="button"
                    >
                      {reviewImageFile?.name ?? "Choose image…"}
                    </button>
                  ) : null}
                  {reviewTool === "attachment" ? (
                    <button
                      className="secondary-action"
                      onClick={() => reviewAttachmentInputRef.current?.click()}
                      type="button"
                    >
                      {reviewAttachmentFile?.name ?? "Choose file…"}
                    </button>
                  ) : null}
                  {reviewTool === "image-transform" ? (
                    <small className="field-help">
                      Repositioning image object {reviewImageXref ?? ""}.
                    </small>
                  ) : null}
                  <button
                    className="primary-action"
                    disabled={busy || !reviewRect}
                    onClick={applyReviewTool}
                    type="button"
                  >
                    Apply
                  </button>
                </>
              ) : (
                <p className="review-readonly">
                  {inspection?.depth === "basic"
                    ? "Choose a Linux engine to edit review objects."
                    : "This engine exposes inspection only."}
                </p>
              )}
            </section>

            <section className="review-section review-objects">
              <div className="organize-heading">
                <strong>On this page</strong>
              </div>
              {pageAnnotations.map((annotation) => (
                <div className="review-object-row" key={`a-${annotation.xref}`}>
                  <span className="review-object-copy">
                    <b>{annotation.type}</b>
                    <small>
                      {annotation.content || annotation.subject || "Annotation"}
                    </small>
                  </span>
                  {supportedCapabilities.has("annotation.delete") ? (
                    <button
                      aria-label={`Delete ${annotation.type}`}
                      disabled={busy}
                      onClick={() =>
                        void performOperation("Deleted annotation", (current) =>
                          current.deleteAnnotation(activePage, annotation.xref)
                        )
                      }
                      title="Delete"
                      type="button"
                    >
                      ×
                    </button>
                  ) : null}
                </div>
              ))}
              {pageLinks.map((link) => (
                <div className="review-object-row" key={`l-${link.xref}`}>
                  <span className="review-object-copy">
                    <b>Link</b>
                    <small>
                      {link.uri ?? `Page ${(link.targetPageIndex ?? 0) + 1}`}
                    </small>
                  </span>
                  {supportedCapabilities.has("link.delete") ? (
                    <button
                      aria-label="Delete link"
                      disabled={busy}
                      onClick={() =>
                        void performOperation("Deleted link", (current) =>
                          current.deleteLink(activePage, link.xref)
                        )
                      }
                      title="Delete"
                      type="button"
                    >
                      ×
                    </button>
                  ) : null}
                </div>
              ))}
              {pageImages.map((image) => {
                const occurrence = image.occurrences.find(
                  (item) => item.pageIndex === activePage
                );
                return (
                  <div
                    className="review-object-row image-row"
                    key={`i-${image.xref}`}
                  >
                    <span className="review-object-copy">
                      <b>Image</b>
                      <small>
                        {image.width} × {image.height}px
                        {image.editable ? "" : " · shared"}
                      </small>
                    </span>
                    {image.editable ? (
                      <span className="review-object-actions">
                        {supportedCapabilities.has("image.replace") ? (
                          <button
                            aria-label="Replace image"
                            disabled={busy}
                            onClick={() => {
                              pendingImageReplacementXrefRef.current =
                                image.xref;
                              reviewImageInputRef.current?.click();
                            }}
                            title="Replace"
                            type="button"
                          >
                            ↻
                          </button>
                        ) : null}
                        {supportedCapabilities.has("image.transform") &&
                        occurrence ? (
                          <button
                            aria-label="Reposition image"
                            disabled={busy}
                            onClick={() => {
                              setReviewTool("image-transform");
                              setReviewImageXref(image.xref);
                              setReviewRect(occurrence.rect);
                            }}
                            title="Reposition"
                            type="button"
                          >
                            ↔
                          </button>
                        ) : null}
                        {supportedCapabilities.has("image.delete") ? (
                          <button
                            aria-label="Delete image"
                            disabled={busy}
                            onClick={() =>
                              void performOperation(
                                "Deleted image",
                                (current) =>
                                  current.deleteImage(activePage, image.xref)
                              )
                            }
                            title="Delete"
                            type="button"
                          >
                            ×
                          </button>
                        ) : null}
                      </span>
                    ) : null}
                  </div>
                );
              })}
              {pageAnnotations.length + pageLinks.length + pageImages.length ===
              0 ? (
                <span className="review-empty">No review objects.</span>
              ) : null}
            </section>

            {supportedCapabilities.has("metadata.update") ? (
              <details className="review-details">
                <summary>Metadata</summary>
                <div>
                  {(["title", "author", "subject", "keywords"] as const).map(
                    (field) => (
                      <label htmlFor={`metadata-${field}`} key={field}>
                        <span>{field}</span>
                        <input
                          id={`metadata-${field}`}
                          onChange={(event) =>
                            setMetadataDraft((current) => ({
                              ...current,
                              [field]: event.target.value,
                            }))
                          }
                          type="text"
                          value={metadataDraft[field]}
                        />
                      </label>
                    )
                  )}
                  <button
                    className="secondary-action"
                    disabled={busy}
                    onClick={applyMetadata}
                    type="button"
                  >
                    Update metadata
                  </button>
                </div>
              </details>
            ) : null}

            {supportedCapabilities.has("outline.set") ? (
              <details className="review-details">
                <summary>Bookmarks</summary>
                <div>
                  <textarea
                    aria-label="Bookmarks"
                    onChange={(event) => setOutlineSpec(event.target.value)}
                    placeholder="1 | 1 | Introduction"
                    rows={4}
                    value={outlineSpec}
                  />
                  <small className="field-help">Level | page | title</small>
                  <button
                    className="secondary-action"
                    disabled={busy}
                    onClick={applyOutline}
                    type="button"
                  >
                    Update bookmarks
                  </button>
                </div>
              </details>
            ) : null}

            {supportedCapabilities.has("page.header-footer.add") ||
            supportedCapabilities.has("page.number.add") ||
            supportedCapabilities.has("page.watermark.add") ? (
              <details className="review-details">
                <summary>Page marks</summary>
                <div>
                  <label htmlFor="page-mark-kind">
                    <span>Kind</span>
                    <select
                      id="page-mark-kind"
                      onChange={(event) =>
                        setReviewMarkKind(event.target.value as ReviewMarkKind)
                      }
                      value={reviewMarkKind}
                    >
                      {supportedCapabilities.has("page.watermark.add") ? (
                        <option value="watermark">Watermark</option>
                      ) : null}
                      {supportedCapabilities.has("page.header-footer.add") ? (
                        <>
                          <option value="header">Header</option>
                          <option value="footer">Footer</option>
                        </>
                      ) : null}
                      {supportedCapabilities.has("page.number.add") ? (
                        <option value="numbers">Page numbers</option>
                      ) : null}
                    </select>
                  </label>
                  <label htmlFor="page-mark-text">
                    <span>
                      {reviewMarkKind === "numbers" ? "Format" : "Text"}
                    </span>
                    <input
                      id="page-mark-text"
                      onChange={(event) =>
                        setReviewMarkText(event.target.value)
                      }
                      placeholder={
                        reviewMarkKind === "numbers"
                          ? "Page {page} of {pages}"
                          : "DRAFT"
                      }
                      type="text"
                      value={reviewMarkText}
                    />
                  </label>
                  <label htmlFor="page-mark-pages">
                    <span>Pages</span>
                    <input
                      id="page-mark-pages"
                      onChange={(event) =>
                        setReviewMarkPages(event.target.value)
                      }
                      placeholder={`1-${document.pageCount}`}
                      type="text"
                      value={reviewMarkPages}
                    />
                  </label>
                  {reviewMarkKind === "numbers" ? (
                    <label htmlFor="page-number-position">
                      <span>Position</span>
                      <select
                        id="page-number-position"
                        onChange={(event) =>
                          setReviewNumberPosition(
                            event.target.value as typeof reviewNumberPosition
                          )
                        }
                        value={reviewNumberPosition}
                      >
                        <option value="bottom-right">Bottom right</option>
                        <option value="bottom-center">Bottom center</option>
                        <option value="bottom-left">Bottom left</option>
                        <option value="top-right">Top right</option>
                        <option value="top-center">Top center</option>
                        <option value="top-left">Top left</option>
                      </select>
                    </label>
                  ) : null}
                  <button
                    className="secondary-action"
                    disabled={busy}
                    onClick={applyPageMark}
                    type="button"
                  >
                    Apply page mark
                  </button>
                </div>
              </details>
            ) : null}

            {supportedCapabilities.has("document.compare") ? (
              <details className="review-details">
                <summary>Compare</summary>
                <div>
                  <button
                    className="secondary-action"
                    disabled={busy}
                    onClick={() => reviewCompareInputRef.current?.click()}
                    type="button"
                  >
                    Choose comparison PDF…
                  </button>
                  {comparison ? (
                    <dl className="comparison-result">
                      <div>
                        <dt>Changed pages</dt>
                        <dd>{comparison.summary.changedPages}</dd>
                      </div>
                      <div>
                        <dt>Text match</dt>
                        <dd>
                          {Math.round(
                            comparison.summary.meanTextSimilarity * 100
                          )}
                          %
                        </dd>
                      </div>
                      <div>
                        <dt>Page delta</dt>
                        <dd>{comparison.summary.pageCountDelta}</dd>
                      </div>
                    </dl>
                  ) : null}
                </div>
              </details>
            ) : null}

            <input
              accept="image/*"
              aria-hidden="true"
              className="visually-hidden"
              onChange={handleReviewImageInput}
              ref={reviewImageInputRef}
              tabIndex={-1}
              type="file"
            />
            <input
              aria-hidden="true"
              className="visually-hidden"
              onChange={handleReviewAttachmentInput}
              ref={reviewAttachmentInputRef}
              tabIndex={-1}
              type="file"
            />
            <input
              accept="application/pdf,.pdf"
              aria-hidden="true"
              className="visually-hidden"
              onChange={(event) => void handleReviewCompareInput(event)}
              ref={reviewCompareInputRef}
              tabIndex={-1}
              type="file"
            />
          </div>
        ) : null}

        {mode === "page" ? (
          <div className="inspector-body page-actions organize-inspector">
            <section className="organize-section">
              <div className="organize-heading">
                <strong>Pages</strong>
                <span>Active {activePage + 1}</span>
              </div>
              <label htmlFor="organize-pages">Selection</label>
              <input
                id="organize-pages"
                onChange={(event) => setOrganizePages(event.target.value)}
                placeholder={`Page ${activePage + 1}`}
                type="text"
                value={organizePages}
              />
              <small className="field-help">
                Leave blank for the active page, or enter 1-3, 5.
              </small>
              <div className="organize-actions">
                <button
                  disabled={busy}
                  onClick={() =>
                    runSelectedMutation(
                      "Rotated selected pages left",
                      (current, indexes) =>
                        rotatePagesSequentially(current, indexes, -1)
                    )
                  }
                  type="button"
                >
                  ↶ <span>Rotate left</span>
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    runSelectedMutation(
                      "Rotated selected pages right",
                      (current, indexes) =>
                        rotatePagesSequentially(current, indexes, 1)
                    )
                  }
                  type="button"
                >
                  ↷ <span>Rotate right</span>
                </button>
                <button
                  disabled={activePage === 0 || busy}
                  onClick={() =>
                    void performOperation("Moved page earlier", (current) =>
                      current.movePage(activePage, activePage - 1)
                    )
                  }
                  type="button"
                >
                  ↑ <span>Move earlier</span>
                </button>
                <button
                  disabled={activePage === document.pageCount - 1 || busy}
                  onClick={() =>
                    void performOperation("Moved page later", (current) =>
                      current.movePage(activePage, activePage + 1)
                    )
                  }
                  type="button"
                >
                  ↓ <span>Move later</span>
                </button>
                {supportedCapabilities.has("page.duplicate") ? (
                  <button
                    disabled={busy}
                    onClick={() =>
                      void performOperation("Duplicated page", (current) =>
                        current.duplicatePage(activePage)
                      )
                    }
                    type="button"
                  >
                    ⧉ <span>Duplicate page</span>
                  </button>
                ) : null}
                {supportedCapabilities.has("page.extract") ? (
                  <button
                    disabled={busy}
                    onClick={extractSelectedPages}
                    type="button"
                  >
                    ↓ <span>Extract selection</span>
                  </button>
                ) : null}
                {supportedCapabilities.has("page.insert") ? (
                  <>
                    <button
                      disabled={busy}
                      onClick={() => requestInsertPages(activePage)}
                      type="button"
                    >
                      ＋ <span>Insert before</span>
                    </button>
                    <button
                      disabled={busy}
                      onClick={() => requestInsertPages(activePage + 1)}
                      type="button"
                    >
                      ＋ <span>Insert after</span>
                    </button>
                  </>
                ) : null}
                <button
                  aria-pressed={deleteArmedPage === activePage}
                  className={`danger ${deleteArmedPage === activePage ? "is-armed" : ""}`}
                  disabled={document.pageCount === 1 || busy}
                  onClick={() => {
                    if (deleteArmedPage !== activePage) {
                      setDeleteArmedPage(activePage);
                      setStatus(
                        `Press “Confirm delete” to remove page ${activePage + 1}`
                      );
                      return;
                    }
                    setDeleteArmedPage(null);
                    void performOperation("Deleted page", (current) =>
                      current.deletePage(activePage)
                    );
                  }}
                  type="button"
                >
                  ×{" "}
                  <span>
                    {deleteArmedPage === activePage
                      ? "Confirm delete"
                      : "Delete page"}
                  </span>
                </button>
              </div>
              {supportedCapabilities.has("page.reorder") ? (
                <button
                  className="secondary-action"
                  disabled={!organizePages.trim() || busy}
                  onClick={reorderAllPages}
                  type="button"
                >
                  Apply selection as page order
                </button>
              ) : null}
            </section>

            {supportedCapabilities.has("document.split") ? (
              <section className="organize-section">
                <div className="organize-heading">
                  <strong>Document</strong>
                </div>
                {supportedCapabilities.has("document.split") ? (
                  <div className="split-control">
                    <label htmlFor="split-strategy">Split by</label>
                    <select
                      id="split-strategy"
                      onChange={(event) =>
                        setSplitStrategy(event.target.value as SplitStrategy)
                      }
                      value={splitStrategy}
                    >
                      <option value="ranges">Ranges</option>
                      <option value="selected-pages">Page groups</option>
                      <option value="bookmarks">Bookmarks</option>
                      <option value="file-size">File size</option>
                      <option value="blank-pages">Blank pages</option>
                    </select>
                    {splitStrategy === "ranges" ||
                    splitStrategy === "selected-pages" ? (
                      <>
                        <label htmlFor="split-pages">
                          {splitStrategy === "ranges"
                            ? "Output ranges"
                            : "Output groups"}
                        </label>
                        <input
                          id="split-pages"
                          onChange={(event) => setSplitSpec(event.target.value)}
                          placeholder={
                            splitStrategy === "ranges" ? "1-3, 4-6" : "1,3; 2,4"
                          }
                          type="text"
                          value={splitSpec}
                        />
                        <small className="field-help">
                          {splitStrategy === "ranges"
                            ? "Each comma-separated range becomes one PDF."
                            : "Separate output groups with a semicolon."}
                        </small>
                      </>
                    ) : null}
                    {splitStrategy === "bookmarks" ? (
                      <label className="field-row" htmlFor="bookmark-level">
                        <span>Bookmark level</span>
                        <input
                          id="bookmark-level"
                          min="1"
                          onChange={(event) =>
                            setSplitBookmarkLevel(event.target.value)
                          }
                          step="1"
                          type="number"
                          value={splitBookmarkLevel}
                        />
                      </label>
                    ) : null}
                    {splitStrategy === "file-size" ? (
                      <label className="field-row" htmlFor="split-size">
                        <span>Maximum MB</span>
                        <input
                          id="split-size"
                          min="0.01"
                          onChange={(event) =>
                            setSplitMaxMegabytes(event.target.value)
                          }
                          step="0.1"
                          type="number"
                          value={splitMaxMegabytes}
                        />
                      </label>
                    ) : null}
                    {splitStrategy === "blank-pages" ? (
                      <label className="checkbox-row">
                        <input
                          checked={keepBlankPages}
                          onChange={(event) =>
                            setKeepBlankPages(event.target.checked)
                          }
                          type="checkbox"
                        />
                        Keep separator pages
                      </label>
                    ) : null}
                    <button
                      className="secondary-action"
                      disabled={busy}
                      onClick={splitToFiles}
                      type="button"
                    >
                      Split and download
                    </button>
                  </div>
                ) : null}
                {derivedOutputs.length > 0 ? (
                  <div className="output-downloads">
                    <strong>Verified outputs</strong>
                    {derivedOutputs.map((output) => (
                      <div key={`${output.sha256}:${output.name}`}>
                        <span>
                          <b title={output.name}>{output.name}</b>
                          <small>
                            {output.pageCount} page
                            {output.pageCount === 1 ? "" : "s"}
                          </small>
                        </span>
                        <DerivedDownloadLink output={output} />
                      </div>
                    ))}
                  </div>
                ) : null}
              </section>
            ) : null}

            {supportedCapabilities.has("page.crop") ||
            supportedCapabilities.has("page.resize") ||
            supportedCapabilities.has("page.boxes.normalize") ||
            supportedCapabilities.has("page.margins.add") ? (
              <details className="organize-details">
                <summary>Page size and boxes</summary>
                {supportedCapabilities.has("page.crop") ? (
                  <div className="organize-form">
                    <strong>Crop box</strong>
                    <div className="coordinate-grid">
                      {(["left", "bottom", "right", "top"] as const).map(
                        (edge) => (
                          <label htmlFor={`crop-${edge}`} key={edge}>
                            <span>{edge}</span>
                            <input
                              id={`crop-${edge}`}
                              min="0"
                              onChange={(event) =>
                                setCropBox((current) => ({
                                  ...current,
                                  [edge]: event.target.value,
                                }))
                              }
                              placeholder={cropPlaceholder(edge, page)}
                              step="1"
                              type="number"
                              value={cropBox[edge]}
                            />
                          </label>
                        )
                      )}
                    </div>
                    <button
                      className="secondary-action"
                      disabled={busy}
                      onClick={cropSelectedPages}
                      type="button"
                    >
                      Apply crop box
                    </button>
                  </div>
                ) : null}
                {supportedCapabilities.has("page.resize") ? (
                  <div className="organize-form">
                    <strong>Resize</strong>
                    <div className="coordinate-grid">
                      <label htmlFor="resize-width">
                        <span>width</span>
                        <input
                          id="resize-width"
                          min="0.01"
                          onChange={(event) =>
                            setResizeBox((current) => ({
                              ...current,
                              width: event.target.value,
                            }))
                          }
                          placeholder={String(Math.round(page.width))}
                          step="1"
                          type="number"
                          value={resizeBox.width}
                        />
                      </label>
                      <label htmlFor="resize-height">
                        <span>height</span>
                        <input
                          id="resize-height"
                          min="0.01"
                          onChange={(event) =>
                            setResizeBox((current) => ({
                              ...current,
                              height: event.target.value,
                            }))
                          }
                          placeholder={String(Math.round(page.height))}
                          step="1"
                          type="number"
                          value={resizeBox.height}
                        />
                      </label>
                    </div>
                    <label className="field-row" htmlFor="resize-mode">
                      <span>Content</span>
                      <select
                        id="resize-mode"
                        onChange={(event) =>
                          setResizeMode(event.target.value as "fit" | "stretch")
                        }
                        value={resizeMode}
                      >
                        <option value="fit">Fit proportionally</option>
                        <option value="stretch">Stretch to fill</option>
                      </select>
                    </label>
                    <button
                      className="secondary-action"
                      disabled={busy}
                      onClick={resizeSelectedPages}
                      type="button"
                    >
                      Resize selection
                    </button>
                  </div>
                ) : null}
                {supportedCapabilities.has("page.margins.add") ? (
                  <div className="organize-form">
                    <strong>Add margins</strong>
                    <div className="coordinate-grid">
                      {(["left", "bottom", "right", "top"] as const).map(
                        (edge) => (
                          <label htmlFor={`margin-${edge}`} key={edge}>
                            <span>{edge}</span>
                            <input
                              id={`margin-${edge}`}
                              min="0"
                              onChange={(event) =>
                                setPageMargins((current) => ({
                                  ...current,
                                  [edge]: event.target.value,
                                }))
                              }
                              step="1"
                              type="number"
                              value={pageMargins[edge]}
                            />
                          </label>
                        )
                      )}
                    </div>
                    <button
                      className="secondary-action"
                      disabled={busy}
                      onClick={addMarginsToSelectedPages}
                      type="button"
                    >
                      Add margins
                    </button>
                  </div>
                ) : null}
                {supportedCapabilities.has("page.boxes.normalize") ? (
                  <button
                    className="secondary-action"
                    disabled={busy}
                    onClick={() =>
                      runSelectedMutation(
                        "Normalized selected page boxes",
                        (current, indexes) =>
                          current.normalizePageBoxes(indexes, "media")
                      )
                    }
                    type="button"
                  >
                    Normalize boxes to media
                  </button>
                ) : null}
              </details>
            ) : null}

            <div className="page-facts">
              <span>
                <b>
                  {Math.round(page.width)} × {Math.round(page.height)}
                </b>
                points
              </span>
              <span>
                <b>{page.textObjectCount}</b>text objects
              </span>
              <span>
                <b>{page.imageObjectCount}</b>image objects
              </span>
              <span>
                <b>{Math.round(page.imageCoverage * 100)}%</b>largest image
              </span>
            </div>
            <input
              accept="application/pdf,.pdf"
              aria-hidden="true"
              className="visually-hidden"
              data-file-action="insert"
              onChange={handleInsertInput}
              ref={insertInputRef}
              tabIndex={-1}
              type="file"
            />
          </div>
        ) : null}

        {mode === "patch" ? (
          <div className="inspector-body">
            <div className="searchable-control">
              <div>
                <strong>Search and copy</strong>
                <span>
                  {scanPagesNeedingOcr.length === 0
                    ? "Available in this document"
                    : `${scanPagesNeedingOcr.length} scan page${scanPagesNeedingOcr.length === 1 ? "" : "s"} remaining`}
                </span>
              </div>
              {scanPagesNeedingOcr.length > 0 &&
              engineCapabilities?.capabilities.includes(
                "ocr.searchable-pdf.create"
              ) ? (
                <>
                  <label htmlFor="ocr-language">Language</label>
                  <select
                    id="ocr-language"
                    onChange={(event) =>
                      setOcrLanguage(event.target.value as "eng" | "fas")
                    }
                    value={ocrLanguage}
                  >
                    <option value="eng">English</option>
                    <option
                      disabled={engineSelection === "browser"}
                      value="fas"
                    >
                      Persian{engineSelection === "browser" ? " · Linux" : ""}
                    </option>
                  </select>
                  {engineSelection === "browser" ? (
                    <>
                      <label htmlFor="browser-ocr-model">Model</label>
                      <select
                        id="browser-ocr-model"
                        onChange={(event) =>
                          setBrowserOcrTier(
                            event.target.value as BrowserOcrTier
                          )
                        }
                        value={browserOcrTier}
                      >
                        <option value="tiny">Fast · 6.0 MB</option>
                        <option value="small">Large · 29.8 MB</option>
                      </select>
                      <label htmlFor="browser-ocr-runtime">Runtime</label>
                      <select
                        id="browser-ocr-runtime"
                        onChange={(event) =>
                          setBrowserOcrBackend(
                            event.target.value as BrowserOcrBackend
                          )
                        }
                        value={browserOcrBackend}
                      >
                        <option value="wasm">WASM</option>
                        <option
                          disabled={!browserDevice?.webGpu.available}
                          value="webgpu"
                        >
                          WebGPU
                          {browserDevice?.webGpu.available
                            ? " · experimental"
                            : " · unavailable"}
                        </option>
                      </select>
                      <small className="ocr-device-status">
                        {browserDevice
                          ? `${browserDevice.hardwareConcurrency} logical cores · ${browserDevice.wasmThreads ? "threading available" : "single-thread only"} · ${browserDevice.webGpu.available ? "WebGPU ready" : "WebGPU unavailable"}`
                          : "Checking this device…"}
                      </small>
                      <div className="ocr-cache-row">
                        <span>
                          {browserOcrCacheLabel(
                            browserOcrCache,
                            selectedBrowserOcrCached,
                            browserOcrModelBytes
                          )}
                        </span>
                        <div>
                          <button
                            disabled={
                              browserOcrCacheBusy ||
                              selectedBrowserOcrCached ||
                              !browserOcrCache?.available
                            }
                            onClick={() => void cacheSelectedBrowserOcrModel()}
                            type="button"
                          >
                            {browserOcrCacheActionLabel(
                              browserOcrCache,
                              selectedBrowserOcrCached
                            )}
                          </button>
                          {browserOcrCache &&
                          browserOcrCache.totalCachedBytes > 0 ? (
                            <button
                              disabled={browserOcrCacheBusy}
                              onClick={() => void clearBrowserOcrModels()}
                              type="button"
                            >
                              Clear
                            </button>
                          ) : null}
                        </div>
                      </div>
                      {browserOcrRecommendation?.recommendedExecution ===
                      "linux" ? (
                        <p className="ocr-engine-recommendation">
                          Local Linux recommended:{" "}
                          {browserOcrRecommendation.reasons[0]}. The browser
                          will not switch or upload this PDF automatically.
                        </p>
                      ) : null}
                    </>
                  ) : null}
                  <button
                    className="primary-action"
                    disabled={
                      busy ||
                      browserOcrCacheBusy ||
                      (engineSelection === "browser" && ocrLanguage !== "eng")
                    }
                    onClick={makeSearchable}
                    type="button"
                  >
                    Make searchable
                  </button>
                  <small>
                    {engineSelection === "browser"
                      ? `Official PP-OCRv6 · ${formatMegabytes(browserOcrModelBytes)} · ${browserOcrBackend.toUpperCase()}. Visible pixels stay unchanged.`
                      : "PP-OCRv6 runs through the selected Linux engine. Visible pixels stay unchanged."}
                  </small>
                </>
              ) : null}
              {ocrRecords.length > 0 ? (
                <button
                  className="ocr-record-export"
                  onClick={exportOcrRecords}
                  type="button"
                >
                  Export OCR record
                </button>
              ) : null}
            </div>

            {engineCapabilities?.capabilities.includes("scan.patch") ? (
              <div className="visible-repair-control">
                <p className="scan-instruction">
                  Drag over the area to replace.
                </p>
                <label htmlFor="patch-text">Replacement</label>
                <textarea
                  id="patch-text"
                  onChange={(event) => setPatchText(event.target.value)}
                  placeholder="Type replacement…"
                  rows={3}
                  value={patchText}
                />
                <button
                  className="primary-action"
                  disabled={busy || !patchRect || !patchText.trim()}
                  onClick={applyPatch}
                  type="button"
                >
                  Apply
                </button>
                <dl className="object-details">
                  <div>
                    <dt>Selection</dt>
                    <dd>{patchRect ? rectToLabel(patchRect) : "None"}</dd>
                  </div>
                  <div>
                    <dt>Page lane</dt>
                    <dd>{page.lane}</dd>
                  </div>
                </dl>
              </div>
            ) : null}
            <details className="ocr-import">
              <summary>Import OCR data</summary>
              <div>
                <p>
                  Import PP-OCRv6 <code>*.words.jsonl</code> without changing
                  the visible scan.
                </p>
                <button
                  disabled={
                    busy ||
                    !engineCapabilities?.capabilities.includes(
                      "ocr.searchable-layer.add"
                    )
                  }
                  onClick={() => ocrInputRef.current?.click()}
                  type="button"
                >
                  Import JSONL
                </button>
              </div>
            </details>
          </div>
        ) : null}

        {error ? (
          <div className="editor-error" role="alert">
            {error}
          </div>
        ) : null}
      </aside>

      {pendingDocumentAction ? (
        <div className="unsaved-prompt" role="alert">
          <div>
            <strong>Edited document still open</strong>
            <span>
              Export the PDF first if you need to keep these local changes.
            </span>
          </div>
          <div className="unsaved-actions">
            <button
              onClick={() => setPendingDocumentAction(null)}
              type="button"
            >
              Keep editing
            </button>
            <button
              className="discard-action"
              onClick={continuePendingDocumentAction}
              type="button"
            >
              {pendingDocumentAction === "open"
                ? "Open anyway"
                : "Close anyway"}
            </button>
          </div>
        </div>
      ) : null}

      <input
        accept="application/pdf,.pdf"
        aria-hidden="true"
        className="visually-hidden"
        onChange={handleFileInput}
        ref={fileInputRef}
        tabIndex={-1}
        type="file"
      />
      <input
        accept="application/pdf,.pdf"
        aria-hidden="true"
        className="visually-hidden"
        data-file-action="merge"
        multiple
        onChange={handleMergeInput}
        ref={mergeInputRef}
        tabIndex={-1}
        type="file"
      />
      <input
        accept="application/x-ndjson,application/json,.jsonl"
        aria-hidden="true"
        className="visually-hidden"
        onChange={(event) => void handleOcrInput(event)}
        ref={ocrInputRef}
        tabIndex={-1}
        type="file"
      />
    </main>
  );
}
