export function isLoopbackEndpoint(value: string): boolean {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return false;
  }
  if (!(url.protocol === "http:" || url.protocol === "https:")) {
    return false;
  }
  const hostname = url.hostname.replace(/^\[|\]$/gu, "").toLowerCase();
  if (hostname === "localhost" || hostname === "::1") {
    return true;
  }
  const octets = hostname.split(".").map((part) => Number.parseInt(part, 10));
  return (
    octets.length === 4 &&
    octets.every(
      (part) => Number.isInteger(part) && part >= 0 && part <= 255
    ) &&
    octets[0] === 127
  );
}

export function assertLocalServiceEndpoint(value: string): void {
  if (!isLoopbackEndpoint(value)) {
    throw new Error(
      "The local Linux engine must use localhost, 127.0.0.0/8, or ::1"
    );
  }
}

export function assertUploadConsent(
  endpoint: string,
  remoteUploadConsented: boolean
): void {
  if (!(isLoopbackEndpoint(endpoint) || remoteUploadConsented)) {
    throw new Error(
      "This engine is remote. Explicit upload consent is required before PDF bytes can be sent."
    );
  }
}

export function remoteUploadNotice(remoteUploadConsented: boolean): string {
  return remoteUploadConsented
    ? "remote upload approved for this endpoint"
    : "remote bytes stay blocked until you consent";
}
