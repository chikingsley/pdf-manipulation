import { cleanupExpiredState } from "./cleanup";
import { errorResponse } from "./http";
import { routeRequest } from "./router";

// Required by @cloudflare/containers when a container's outbound network is disabled.
// biome-ignore lint/performance/noBarrelFile: Wrangler discovers the outbound proxy from entrypoint exports.
export { ContainerProxy } from "@cloudflare/containers";
export { PdfLinuxContainer } from "./container";
export { PdfJobWorkflow } from "./workflow";

export default {
  async fetch(request, env): Promise<Response> {
    try {
      const url = new URL(request.url);
      if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
        return await routeRequest(request, env);
      }
      return env.ASSETS.fetch(request);
    } catch (error) {
      return errorResponse(error);
    }
  },
  scheduled(_controller, env, context): void {
    context.waitUntil(
      cleanupExpiredState(env)
        .then((result) => {
          console.log(
            JSON.stringify({ event: "worker.cleanup.completed", ...result })
          );
        })
        .catch((error: unknown) => {
          console.error(
            JSON.stringify({
              error: error instanceof Error ? error.message : String(error),
              event: "worker.cleanup.failed",
            })
          );
          throw error;
        })
    );
  },
} satisfies ExportedHandler<Env>;
