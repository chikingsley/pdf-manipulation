import { describe, expect, it } from "vitest";

import { RenderScheduler } from "../src/engine/render-scheduler";

function rendered(marker: number, bytes = 4) {
  return {
    height: 1,
    rgba: new Uint8ClampedArray(bytes).fill(marker),
    width: Math.max(1, bytes / 4),
  };
}

describe("bounded render scheduler", () => {
  it("deduplicates identical renders and caches the completed result", async () => {
    let calls = 0;
    const scheduler = new RenderScheduler(() => {
      calls += 1;
      return Promise.resolve(rendered(7));
    });

    const first = scheduler.render(0, 1, 4, "page");
    const duplicate = scheduler.render(0, 1, 4, "thumbnail");
    expect(await first).toBe(await duplicate);
    expect(await scheduler.render(0, 1, 4, "page")).toBe(await first);
    expect(calls).toBe(1);
  });

  it("runs one renderer at a time and promotes page work over queued thumbnails", async () => {
    const releases: Array<() => void> = [];
    const started: number[] = [];
    const scheduler = new RenderScheduler(
      (pageIndex) =>
        new Promise((resolve) => {
          started.push(pageIndex);
          releases.push(() => resolve(rendered(pageIndex)));
        })
    );

    const thumbnailOne = scheduler.render(1, 0.2, 1, "thumbnail");
    const thumbnailTwo = scheduler.render(2, 0.2, 1, "thumbnail");
    const page = scheduler.render(0, 1, 1, "page");
    expect(started).toEqual([1]);
    releases.shift()?.();
    await thumbnailOne;
    expect(started).toEqual([1, 0]);
    releases.shift()?.();
    await page;
    expect(started).toEqual([1, 0, 2]);
    releases.shift()?.();
    await thumbnailTwo;
  });

  it("evicts least-recently-used renders at the byte cap", async () => {
    let calls = 0;
    const scheduler = new RenderScheduler(
      (pageIndex) => {
        calls += 1;
        return Promise.resolve(rendered(pageIndex, 8));
      },
      { maxBytes: 16, maxEntries: 10 }
    );

    await scheduler.render(0, 1, 1, "page");
    await scheduler.render(1, 1, 1, "page");
    await scheduler.render(0, 1, 1, "page");
    await scheduler.render(2, 1, 1, "page");
    await scheduler.render(1, 1, 1, "page");
    expect(calls).toBe(4);
  });
});
