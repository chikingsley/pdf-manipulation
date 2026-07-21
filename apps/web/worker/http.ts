const JSON_HEADERS = {
  "Cache-Control": "no-store",
  "Content-Type": "application/json; charset=utf-8",
  "X-Content-Type-Options": "nosniff",
} as const;

export class HttpError extends Error {
  readonly code: string;
  readonly details?: Record<string, unknown>;
  readonly status: number;

  constructor(
    status: number,
    code: string,
    message: string,
    details?: Record<string, unknown>,
    options?: ErrorOptions
  ) {
    super(message, options);
    this.name = "HttpError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function jsonResponse(
  value: unknown,
  status = 200,
  headers?: HeadersInit
): Response {
  const responseHeaders = new Headers(JSON_HEADERS);
  if (headers) {
    const additions = new Headers(headers);
    for (const [name, headerValue] of additions) {
      responseHeaders.set(name, headerValue);
    }
  }
  return new Response(JSON.stringify(value), {
    headers: responseHeaders,
    status,
  });
}

export function errorResponse(error: unknown): Response {
  if (error instanceof HttpError) {
    return jsonResponse(
      {
        error: {
          code: error.code,
          ...(error.details ? { details: error.details } : {}),
          message: error.message,
        },
      },
      error.status
    );
  }
  console.error(
    JSON.stringify({
      error:
        error instanceof Error
          ? { message: error.message, name: error.name }
          : { message: String(error), name: "UnknownError" },
      event: "worker.request.failed",
    })
  );
  return jsonResponse(
    {
      error: {
        code: "internal_error",
        message: "The hosted control plane could not complete the request.",
      },
    },
    500
  );
}

export function proxiedResponse(response: Response): Response {
  const headers = new Headers(response.headers);
  headers.set("Cache-Control", "no-store");
  headers.set("X-Content-Type-Options", "nosniff");
  headers.delete("Access-Control-Allow-Origin");
  headers.delete("Connection");
  return new Response(response.body, {
    headers,
    status: response.status,
    statusText: response.statusText,
  });
}

export async function readJsonObject(
  request: Request,
  maxBytes = 1024 * 1024
): Promise<Record<string, unknown>> {
  const contentLength = contentLengthHeader(request);
  if (contentLength !== null && contentLength > maxBytes) {
    throw new HttpError(
      413,
      "json_body_too_large",
      `The JSON request exceeds ${maxBytes} bytes.`
    );
  }
  const contentType = request.headers.get("Content-Type")?.toLowerCase() ?? "";
  if (!contentType.startsWith("application/json")) {
    throw new HttpError(
      415,
      "unsupported_media_type",
      "Use application/json for this endpoint."
    );
  }
  let value: unknown;
  try {
    value = await request.json();
  } catch (cause) {
    // biome-ignore lint/style/useErrorCause: HttpError forwards causes through its fifth constructor argument.
    throw new HttpError(
      400,
      "invalid_json",
      "The request body is not valid JSON.",
      undefined,
      { cause }
    );
  }
  if (!(value && typeof value === "object" && !Array.isArray(value))) {
    throw new HttpError(
      400,
      "invalid_json_object",
      "The JSON body must be an object."
    );
  }
  return value as Record<string, unknown>;
}

export function contentLengthHeader(request: Request): number | null {
  const raw = request.headers.get("Content-Length");
  if (raw === null) {
    return null;
  }
  const value = Number(raw);
  if (!(Number.isSafeInteger(value) && value >= 0)) {
    throw new HttpError(
      400,
      "invalid_content_length",
      "Content-Length must be a nonnegative integer."
    );
  }
  return value;
}

export function requireContentLength(
  request: Request,
  options: { max: number; min?: number }
): number {
  const value = contentLengthHeader(request);
  if (value === null) {
    throw new HttpError(
      411,
      "content_length_required",
      "Content-Length is required for hosted uploads."
    );
  }
  const minimum = options.min ?? 1;
  if (value < minimum) {
    throw new HttpError(400, "empty_upload", "The uploaded body is empty.");
  }
  if (value > options.max) {
    throw new HttpError(
      413,
      "upload_too_large",
      `The upload exceeds the ${options.max}-byte hosted limit.`,
      { maxBytes: options.max }
    );
  }
  return value;
}
