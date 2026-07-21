import { createRemoteJWKSet, jwtVerify } from "jose";

import { HttpError } from "./http";

const DEV_SUBJECT_HEADER = "X-PDF-Workbench-Dev-Subject";
const ACCESS_ASSERTION_HEADER = "Cf-Access-Jwt-Assertion";
const BASE64_PADDING_PATTERN = /[=]+$/u;
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "::1", "localhost"]);

export interface AuthenticatedActor {
  id: string;
}

function base64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary)
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(BASE64_PADDING_PATTERN, "");
}

async function actorId(subject: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(subject)
  );
  return base64Url(new Uint8Array(digest));
}

function loopbackRequest(request: Request): boolean {
  return LOOPBACK_HOSTS.has(new URL(request.url).hostname);
}

function accessIssuer(env: Env): URL {
  if (!(env.CF_ACCESS_AUD && env.CF_ACCESS_TEAM_DOMAIN)) {
    throw new HttpError(
      503,
      "access_not_configured",
      "Hosted authentication needs a Cloudflare Access team domain and audience."
    );
  }
  let issuer: URL;
  try {
    issuer = new URL(env.CF_ACCESS_TEAM_DOMAIN);
  } catch (cause) {
    // biome-ignore lint/style/useErrorCause: HttpError forwards causes through its fifth constructor argument.
    throw new HttpError(
      503,
      "access_domain_invalid",
      "The configured Cloudflare Access team domain is invalid.",
      undefined,
      { cause }
    );
  }
  if (
    issuer.protocol !== "https:" ||
    !issuer.hostname.endsWith(".cloudflareaccess.com") ||
    issuer.pathname !== "/"
  ) {
    throw new HttpError(
      503,
      "access_domain_invalid",
      "The Access team domain must be an HTTPS cloudflareaccess.com origin."
    );
  }
  return issuer;
}

async function authenticateAccess(
  request: Request,
  env: Env
): Promise<AuthenticatedActor> {
  const token = request.headers.get(ACCESS_ASSERTION_HEADER);
  if (!token) {
    throw new HttpError(
      401,
      "authentication_required",
      "Sign in before using hosted document processing."
    );
  }
  const issuer = accessIssuer(env);
  try {
    const jwks = createRemoteJWKSet(new URL("/cdn-cgi/access/certs", issuer));
    const { payload } = await jwtVerify(token, jwks, {
      audience: env.CF_ACCESS_AUD,
      issuer: issuer.origin,
    });
    const subject = payload.sub ?? payload.email;
    if (typeof subject !== "string" || subject.length === 0) {
      throw new Error("Access token has no stable subject");
    }
    return { id: await actorId(subject) };
  } catch (error) {
    console.warn(
      JSON.stringify({
        error: error instanceof Error ? error.message : String(error),
        event: "worker.auth.rejected",
      })
    );
    // biome-ignore lint/style/useErrorCause: HttpError forwards causes through its fifth constructor argument.
    throw new HttpError(
      401,
      "authentication_invalid",
      "The hosted authentication assertion was rejected.",
      undefined,
      { cause: error }
    );
  }
}

async function authenticateDevelopment(
  request: Request
): Promise<AuthenticatedActor> {
  if (!loopbackRequest(request)) {
    throw new HttpError(
      403,
      "development_auth_forbidden",
      "Development authentication is restricted to loopback requests."
    );
  }
  const explicitSubject = request.headers.get(DEV_SUBJECT_HEADER)?.trim();
  if (explicitSubject && explicitSubject.length > 200) {
    throw new HttpError(
      400,
      "development_subject_invalid",
      `${DEV_SUBJECT_HEADER} must contain at most 200 characters.`
    );
  }
  const subject = explicitSubject || "local-browser";
  return { id: await actorId(subject) };
}

export function authenticateRequest(
  request: Request,
  env: Env
): Promise<AuthenticatedActor> {
  const mode = String(env.AUTH_MODE);
  if (mode === "access") {
    return authenticateAccess(request, env);
  }
  if (mode === "development") {
    return authenticateDevelopment(request);
  }
  throw new HttpError(
    503,
    "authentication_mode_invalid",
    "The hosted authentication mode is invalid."
  );
}
