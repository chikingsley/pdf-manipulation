const HISTORY_DATABASE = "pdf-workbench-history";
const HISTORY_DATABASE_VERSION = 1;
const HISTORY_OBJECT_STORE = "revisions";
const DEFAULT_MEMORY_BYTES = 32 * 1024 * 1024;
const DEFAULT_STORED_BYTES = 512 * 1024 * 1024;

interface StoredRevision {
  bytes: ArrayBuffer;
  id: string;
  sizeBytes: number;
}

export interface HistoryPersistence {
  clear: () => Promise<void>;
  delete: (id: string) => Promise<void>;
  get: (id: string) => Promise<Uint8Array<ArrayBuffer> | null>;
  put: (id: string, bytes: Uint8Array<ArrayBuffer>) => Promise<void>;
}

export interface HistoryStoreOptions {
  maxMemoryBytes?: number;
  maxStoredBytes?: number;
  persistence?: HistoryPersistence | null;
}

export interface HistoryStoreStats {
  capacityBytes: number;
  memoryBytes: number;
  persistedBytes: number;
  revisionCount: number;
  spilloverAvailable: boolean;
  totalBytes: number;
}

class IndexedDbHistoryPersistence implements HistoryPersistence {
  private databasePromise: Promise<IDBDatabase> | null = null;

  async clear(): Promise<void> {
    const database = await this.database();
    await transactionPromise(
      database.transaction(HISTORY_OBJECT_STORE, "readwrite"),
      (store) => store.clear()
    );
  }

  async delete(id: string): Promise<void> {
    const database = await this.database();
    await transactionPromise(
      database.transaction(HISTORY_OBJECT_STORE, "readwrite"),
      (store) => store.delete(id)
    );
  }

  async get(id: string): Promise<Uint8Array<ArrayBuffer> | null> {
    const database = await this.database();
    const record = await transactionPromise<StoredRevision | undefined>(
      database.transaction(HISTORY_OBJECT_STORE, "readonly"),
      (store) => store.get(id)
    );
    return record ? new Uint8Array(record.bytes) : null;
  }

  async put(id: string, bytes: Uint8Array<ArrayBuffer>): Promise<void> {
    const database = await this.database();
    const record: StoredRevision = {
      bytes: bytes.buffer,
      id,
      sizeBytes: bytes.byteLength,
    };
    await transactionPromise(
      database.transaction(HISTORY_OBJECT_STORE, "readwrite"),
      (store) => store.put(record)
    );
  }

  private database(): Promise<IDBDatabase> {
    if (this.databasePromise) {
      return this.databasePromise;
    }
    this.databasePromise = new Promise((resolve, reject) => {
      const request = indexedDB.open(
        HISTORY_DATABASE,
        HISTORY_DATABASE_VERSION
      );
      request.onerror = () =>
        reject(request.error ?? new Error("IndexedDB history open failed"));
      request.onupgradeneeded = () => {
        const database = request.result;
        if (!database.objectStoreNames.contains(HISTORY_OBJECT_STORE)) {
          database.createObjectStore(HISTORY_OBJECT_STORE, { keyPath: "id" });
        }
      };
      request.onsuccess = () => resolve(request.result);
    });
    return this.databasePromise;
  }
}

function transactionPromise<T = IDBValidKey>(
  transaction: IDBTransaction,
  operation: (store: IDBObjectStore) => IDBRequest<T>
): Promise<T> {
  return new Promise((resolve, reject) => {
    const request = operation(transaction.objectStore(HISTORY_OBJECT_STORE));
    request.onerror = () =>
      reject(request.error ?? new Error("IndexedDB history request failed"));
    request.onsuccess = () => resolve(request.result);
    transaction.onabort = () =>
      reject(
        transaction.error ?? new Error("IndexedDB history transaction aborted")
      );
  });
}

function defaultPersistence(): HistoryPersistence | null {
  return typeof indexedDB === "undefined"
    ? null
    : new IndexedDbHistoryPersistence();
}

export class DocumentHistoryStore {
  private counter = 0;

  private readonly maxMemoryBytes: number;

  private readonly maxStoredBytes: number;

  private readonly memory = new Map<string, Uint8Array<ArrayBuffer>>();

  private memoryBytes = 0;

  private readonly order: string[] = [];

  private persistence: HistoryPersistence | null;

  private readonly sizes = new Map<string, number>();

  constructor(options: HistoryStoreOptions = {}) {
    this.maxMemoryBytes = options.maxMemoryBytes ?? DEFAULT_MEMORY_BYTES;
    this.maxStoredBytes = options.maxStoredBytes ?? DEFAULT_STORED_BYTES;
    this.persistence =
      options.persistence === undefined
        ? defaultPersistence()
        : options.persistence;
  }

  async clear(): Promise<void> {
    this.counter = 0;
    this.memory.clear();
    this.memoryBytes = 0;
    this.order.length = 0;
    this.sizes.clear();
    if (this.persistence) {
      try {
        await this.persistence.clear();
      } catch {
        this.persistence = null;
      }
    }
  }

  async delete(id: string): Promise<void> {
    const memoryBytes = this.memory.get(id)?.byteLength ?? 0;
    this.memory.delete(id);
    this.memoryBytes -= memoryBytes;
    this.sizes.delete(id);
    const index = this.order.indexOf(id);
    if (index >= 0) {
      this.order.splice(index, 1);
    }
    if (this.persistence) {
      try {
        await this.persistence.delete(id);
      } catch {
        this.persistence = null;
      }
    }
  }

  async get(id: string): Promise<Uint8Array<ArrayBuffer>> {
    const memory = this.memory.get(id);
    if (memory) {
      return memory.slice();
    }
    if (this.persistence) {
      const persisted = await this.persistence.get(id);
      if (persisted) {
        return persisted;
      }
    }
    throw new Error(
      "This undo checkpoint is no longer available within the browser history limit."
    );
  }

  async put(bytes: Uint8Array): Promise<string> {
    const owned = new Uint8Array(bytes).slice();
    const id = `revision-${Date.now().toString(36)}-${this.counter.toString(36)}`;
    this.counter += 1;
    this.memory.set(id, owned);
    this.memoryBytes += owned.byteLength;
    this.order.push(id);
    this.sizes.set(id, owned.byteLength);
    await this.spillMemory();
    return id;
  }

  stats(): HistoryStoreStats {
    const totalBytes = [...this.sizes.values()].reduce(
      (sum, size) => sum + size,
      0
    );
    return {
      capacityBytes: this.persistence
        ? this.maxStoredBytes
        : this.maxMemoryBytes,
      memoryBytes: this.memoryBytes,
      persistedBytes: totalBytes - this.memoryBytes,
      revisionCount: this.sizes.size,
      spilloverAvailable: this.persistence !== null,
      totalBytes,
    };
  }

  revisionSize(id: string): number {
    return this.sizes.get(id) ?? 0;
  }

  private async spillMemory(): Promise<void> {
    const { persistence } = this;
    if (!persistence) {
      return;
    }
    const spill: Array<{
      bytes: Uint8Array<ArrayBuffer>;
      id: string;
    }> = [];
    let retainedBytes = this.memoryBytes;
    for (const id of this.order) {
      if (retainedBytes <= this.maxMemoryBytes) {
        break;
      }
      const bytes = this.memory.get(id);
      if (bytes) {
        spill.push({ bytes, id });
        retainedBytes -= bytes.byteLength;
      }
    }
    try {
      await Promise.all(
        spill.map(({ bytes, id }) => persistence.put(id, bytes))
      );
    } catch {
      this.persistence = null;
      return;
    }
    for (const { bytes, id } of spill) {
      this.memory.delete(id);
      this.memoryBytes -= bytes.byteLength;
    }
  }
}
