import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { describe, expect, it, vi } from "vitest";

interface FetchEvent {
  request: Request;
  respondWith: (response: Promise<Response>) => void;
}

type FetchHandler = (event: FetchEvent) => void;

function loadFetchHandler(): FetchHandler {
  let fetchHandler: FetchHandler | undefined;
  const cache = {
    addAll: vi.fn(),
    match: vi.fn(async () => new Response("cached")),
    put: vi.fn(),
  };
  runInNewContext(
    readFileSync(new URL("../public/sw-v2.js", import.meta.url), "utf8"),
    {
      caches: {
        keys: vi.fn(async () => []),
        open: vi.fn(async () => cache),
      },
      fetch: vi.fn(),
      Response,
      self: {
        addEventListener(type: string, handler: FetchHandler) {
          if (type === "fetch") {
            fetchHandler = handler;
          }
        },
        location: { origin: "https://pdf.peacockery.studio" },
      },
      URL,
    }
  );
  if (!fetchHandler) {
    throw new Error("Service worker did not register a fetch handler");
  }
  return fetchHandler;
}

describe("service worker request routing", () => {
  it("never caches mutable Linux job responses", () => {
    const respondWith = vi.fn();
    loadFetchHandler()({
      request: new Request(
        "https://pdf.peacockery.studio/linux-engine/v1/jobs/job-1"
      ),
      respondWith,
    });

    expect(respondWith).not.toHaveBeenCalled();
  });

  it("keeps hashed application assets available offline", () => {
    const respondWith = vi.fn();
    loadFetchHandler()({
      request: new Request(
        "https://pdf.peacockery.studio/assets/index-abc123.js"
      ),
      respondWith,
    });

    expect(respondWith).toHaveBeenCalledOnce();
  });
});
