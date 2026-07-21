export type ServiceEngineSelection = "hosted-linux" | "local-linux";

const TAILNET_HOST_PATTERN = /\.ts\.net$/u;

export function isTailnetHostname(hostname: string): boolean {
  return TAILNET_HOST_PATTERN.test(hostname);
}

export function resolveHostedLinuxEndpoint(
  configuredEndpoint: string,
  hostname: string
): string {
  const endpoint = configuredEndpoint.trim();
  if (endpoint) {
    return endpoint;
  }
  return isTailnetHostname(hostname) ? "/linux-engine" : "/api";
}

export function defaultUnlockEngine(
  configuredEndpoint: string,
  hostname: string,
  production: boolean
): ServiceEngineSelection {
  return production || configuredEndpoint.trim() || isTailnetHostname(hostname)
    ? "hosted-linux"
    : "local-linux";
}
