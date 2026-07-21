import { describe, expect, it } from "vitest";

import {
  DocumentHistoryStore,
  type HistoryPersistence,
} from "../src/history-store";

class TestPersistence implements HistoryPersistence {
  readonly values = new Map<string, Uint8Array<ArrayBuffer>>();

  clear(): Promise<void> {
    this.values.clear();
    return Promise.resolve();
  }

  delete(id: string): Promise<void> {
    this.values.delete(id);
    return Promise.resolve();
  }

  get(id: string): Promise<Uint8Array<ArrayBuffer> | null> {
    return Promise.resolve(this.values.get(id)?.slice() ?? null);
  }

  put(id: string, bytes: Uint8Array<ArrayBuffer>): Promise<void> {
    this.values.set(id, bytes.slice());
    return Promise.resolve();
  }
}

describe("bounded document history storage", () => {
  it("spills old revision bytes while retaining every checkpoint", async () => {
    const persistence = new TestPersistence();
    const store = new DocumentHistoryStore({
      maxMemoryBytes: 8,
      maxStoredBytes: 64,
      persistence,
    });
    const first = await store.put(new Uint8Array([1, 2, 3, 4, 5, 6]));
    const second = await store.put(new Uint8Array([7, 8, 9, 10, 11, 12]));

    expect(store.stats()).toMatchObject({
      memoryBytes: 6,
      persistedBytes: 6,
      revisionCount: 2,
      spilloverAvailable: true,
      totalBytes: 12,
    });
    expect([...(await store.get(first))]).toEqual([1, 2, 3, 4, 5, 6]);
    expect([...(await store.get(second))]).toEqual([7, 8, 9, 10, 11, 12]);
  });

  it("deletes orphaned checkpoints and clears the durable store", async () => {
    const persistence = new TestPersistence();
    const store = new DocumentHistoryStore({
      maxMemoryBytes: 0,
      persistence,
    });
    const revision = await store.put(new Uint8Array([1, 2, 3, 4]));
    expect(persistence.values.has(revision)).toBe(true);

    await store.delete(revision);
    await expect(store.get(revision)).rejects.toThrow("no longer available");
    const retained = await store.put(new Uint8Array([5, 6]));
    await store.clear();
    expect(persistence.values.size).toBe(0);
    await expect(store.get(retained)).rejects.toThrow("no longer available");
  });

  it("reports the strict in-memory capacity when IndexedDB is unavailable", async () => {
    const store = new DocumentHistoryStore({
      maxMemoryBytes: 8,
      maxStoredBytes: 64,
      persistence: null,
    });
    await store.put(new Uint8Array([1, 2, 3, 4]));

    expect(store.stats()).toMatchObject({
      capacityBytes: 8,
      memoryBytes: 4,
      spilloverAvailable: false,
    });
  });
});
