import type {
  DocumentEngine,
  RenderedPdfPage,
} from "@pdf-manipulation/document-engine-contract";

const DEFAULT_RENDER_CACHE_BYTES = 48 * 1024 * 1024;
const DEFAULT_RENDER_CACHE_ENTRIES = 24;

export type RenderPriority = "page" | "thumbnail";

interface PendingRender {
  key: string;
  pageIndex: number;
  priority: RenderPriority;
  reject: (reason?: unknown) => void;
  resolve: (value: RenderedPdfPage) => void;
  scale: number;
}

interface CachedRender {
  bytes: number;
  value: RenderedPdfPage;
}

export interface RenderSchedulerOptions {
  maxBytes?: number;
  maxEntries?: number;
}

export class RenderScheduler {
  private active: boolean;

  private cacheBytes = 0;

  private readonly cache = new Map<string, CachedRender>();

  private readonly inFlight = new Map<string, Promise<RenderedPdfPage>>();

  private readonly maxBytes: number;

  private readonly maxEntries: number;

  private readonly queue: PendingRender[] = [];

  private readonly renderPage: (
    pageIndex: number,
    scale: number
  ) => Promise<RenderedPdfPage>;

  constructor(
    renderPage: (pageIndex: number, scale: number) => Promise<RenderedPdfPage>,
    options: RenderSchedulerOptions = {}
  ) {
    this.active = false;
    this.renderPage = renderPage;
    this.maxBytes = options.maxBytes ?? DEFAULT_RENDER_CACHE_BYTES;
    this.maxEntries = options.maxEntries ?? DEFAULT_RENDER_CACHE_ENTRIES;
  }

  clear(): void {
    this.cache.clear();
    this.cacheBytes = 0;
  }

  render(
    pageIndex: number,
    scale: number,
    revision: number,
    priority: RenderPriority
  ): Promise<RenderedPdfPage> {
    const key = `${revision}:${pageIndex}:${scale.toFixed(4)}`;
    const cached = this.cache.get(key);
    if (cached) {
      this.cache.delete(key);
      this.cache.set(key, cached);
      return Promise.resolve(cached.value);
    }
    const existing = this.inFlight.get(key);
    if (existing) {
      return existing;
    }
    const promise = new Promise<RenderedPdfPage>((resolve, reject) => {
      const pending = { key, pageIndex, priority, reject, resolve, scale };
      if (priority === "page") {
        const firstThumbnail = this.queue.findIndex(
          (item) => item.priority === "thumbnail"
        );
        if (firstThumbnail === -1) {
          this.queue.push(pending);
        } else {
          this.queue.splice(firstThumbnail, 0, pending);
        }
      } else {
        this.queue.push(pending);
      }
    });
    this.inFlight.set(key, promise);
    this.drain();
    return promise;
  }

  private drain(): void {
    if (this.active) {
      return;
    }
    const pending = this.queue.shift();
    if (!pending) {
      return;
    }
    this.active = true;
    void this.execute(pending);
  }

  private async execute(pending: PendingRender): Promise<void> {
    try {
      const rendered = await this.renderPage(pending.pageIndex, pending.scale);
      this.store(pending.key, rendered);
      pending.resolve(rendered);
    } catch (error) {
      pending.reject(error);
    } finally {
      this.inFlight.delete(pending.key);
      this.active = false;
      this.drain();
    }
  }

  private store(key: string, value: RenderedPdfPage): void {
    const bytes = value.rgba.byteLength;
    if (bytes > this.maxBytes || this.maxEntries <= 0) {
      return;
    }
    this.cache.set(key, { bytes, value });
    this.cacheBytes += bytes;
    while (
      this.cache.size > this.maxEntries ||
      this.cacheBytes > this.maxBytes
    ) {
      const oldestKey = this.cache.keys().next().value;
      if (oldestKey === undefined) {
        break;
      }
      const oldest = this.cache.get(oldestKey);
      this.cache.delete(oldestKey);
      this.cacheBytes -= oldest?.bytes ?? 0;
    }
  }
}

const schedulers = new WeakMap<DocumentEngine, RenderScheduler>();

export function engineRenderScheduler(engine: DocumentEngine): RenderScheduler {
  const existing = schedulers.get(engine);
  if (existing) {
    return existing;
  }
  const scheduler = new RenderScheduler((pageIndex, scale) =>
    engine.renderPage(pageIndex, scale)
  );
  schedulers.set(engine, scheduler);
  return scheduler;
}

export function clearEngineRenderCache(engine: DocumentEngine): void {
  schedulers.get(engine)?.clear();
}
