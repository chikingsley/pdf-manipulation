import { Container, getContainer } from "@cloudflare/containers";

const HOSTED_ENTRYPOINT = [
  "uv",
  "run",
  "--locked",
  "--no-sync",
  "--package",
  "pdf-linux-engine",
  "pdf-linux-engine",
  "serve",
  "--host",
  "0.0.0.0",
  "--port",
  "8766",
  "--execution",
  "hosted-service",
  "--max-workers",
  "1",
  "--ocr-page-workers",
  "1",
  "--state-dir",
  "/data",
];

export class PdfLinuxContainer extends Container<Env> {
  defaultPort = 8766;
  enableInternet = false;
  entrypoint = HOSTED_ENTRYPOINT;
  requiredPorts = [8766];
  sleepAfter = "10m";

  override onStart(): void {
    console.log(JSON.stringify({ event: "container.started" }));
  }

  override onStop(params: { exitCode: number; reason: string }): void {
    console.log(
      JSON.stringify({
        event: "container.stopped",
        exitCode: params.exitCode,
        reason: params.reason,
      })
    );
  }

  override onError(error: unknown): never {
    console.error(
      JSON.stringify({
        error: error instanceof Error ? error.message : String(error),
        event: "container.failed",
      })
    );
    throw error;
  }
}

export function actorContainer(env: Env, actorId: string): Fetcher {
  const namespace = env.LINUX_ENGINE as DurableObjectNamespace<Container<Env>>;
  return getContainer(namespace, actorId);
}
