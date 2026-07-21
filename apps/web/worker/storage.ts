import { HttpError } from "./http";

const PDF_HEADER = new TextEncoder().encode("%PDF-");
const PDF_HEADER_SCAN_BYTES = 1024;

export function documentSourceKey(actorId: string, documentId: string): string {
  return `owners/${actorId}/documents/${documentId}/source.pdf`;
}

export function documentCurrentKey(
  actorId: string,
  documentId: string
): string {
  return `owners/${actorId}/documents/${documentId}/current.pdf`;
}

export function assetObjectKey(actorId: string, assetId: string): string {
  return `owners/${actorId}/assets/${assetId}`;
}

function includesPdfHeader(bytes: Uint8Array): boolean {
  const limit = Math.max(0, bytes.length - PDF_HEADER.length + 1);
  for (let offset = 0; offset < limit; offset += 1) {
    if (PDF_HEADER.every((value, index) => bytes[offset + index] === value)) {
      return true;
    }
  }
  return false;
}

export async function assertPdfHeader(stream: ReadableStream): Promise<void> {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (total < PDF_HEADER_SCAN_BYTES) {
      // biome-ignore lint/performance/noAwaitInLoops: Stream chunks must be read in order until the fixed probe is full.
      const result = await reader.read();
      if (result.done) {
        break;
      }
      const value = new Uint8Array(result.value);
      const remaining = PDF_HEADER_SCAN_BYTES - total;
      const slice = value.subarray(0, remaining);
      chunks.push(slice);
      total += slice.byteLength;
    }
  } finally {
    await reader.cancel();
  }
  const probe = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    probe.set(chunk, offset);
    offset += chunk.byteLength;
  }
  if (!includesPdfHeader(probe)) {
    throw new HttpError(
      415,
      "pdf_header_missing",
      "The upload has no PDF header in its first 1,024 bytes."
    );
  }
}

export function concatenateStreams(
  streams: ReadableStream<Uint8Array>[]
): ReadableStream<Uint8Array> {
  let index = 0;
  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  return new ReadableStream<Uint8Array>({
    async cancel(reason) {
      await reader?.cancel(reason);
    },
    async pull(controller) {
      while (index < streams.length) {
        reader ??= streams[index]?.getReader() ?? null;
        if (!reader) {
          index += 1;
          continue;
        }
        // biome-ignore lint/performance/noAwaitInLoops: Concatenation must drain each source stream in order.
        const result = await reader.read();
        if (result.done) {
          reader.releaseLock();
          reader = null;
          index += 1;
          continue;
        }
        controller.enqueue(result.value);
        return;
      }
      controller.close();
    },
  });
}

export function r2Metadata(options: {
  expiresAt: string;
  ownerId: string;
  sha256: string;
  type: "asset" | "current" | "source";
}): Record<string, string> {
  return {
    expiresAt: options.expiresAt,
    ownerId: options.ownerId,
    sha256: options.sha256,
    type: options.type,
  };
}
