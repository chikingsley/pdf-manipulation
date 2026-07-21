import { cloudflare } from "@cloudflare/vite-plugin";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const CROSS_ORIGIN_ISOLATION_HEADERS = {
  "Cross-Origin-Embedder-Policy": "require-corp",
  "Cross-Origin-Opener-Policy": "same-origin",
};
const LINUX_ENGINE_PATH_PATTERN = /^\/linux-engine/u;
const LINUX_ENGINE_ARTIFACT_URL_PATTERN =
  /^\/linux-engine\/v1\/documents\/([^/?]+)\/artifact-url(?:\?.*)?$/u;

export default defineConfig({
  build: {
    target: "es2024",
  },
  optimizeDeps: {
    include: ["@embedpdf/pdfium", "pdf-lib"],
  },
  plugins: [react(), cloudflare()],
  preview: {
    headers: CROSS_ORIGIN_ISOLATION_HEADERS,
  },
  server: {
    allowedHosts: ["gmk.tailbce39f.ts.net"],
    headers: CROSS_ORIGIN_ISOLATION_HEADERS,
    proxy: {
      "/linux-engine": {
        bypass: (request, response) => {
          const documentId = LINUX_ENGINE_ARTIFACT_URL_PATTERN.exec(
            request.url ?? ""
          )?.[1];
          if (
            request.method !== "POST" ||
            !documentId ||
            response === undefined
          ) {
            return;
          }
          response.statusCode = 200;
          response.setHeader("Cache-Control", "private, no-store");
          response.setHeader("Content-Type", "application/json; charset=utf-8");
          response.end(
            JSON.stringify({
              url: `/linux-engine/v1/documents/${documentId}/pdf`,
            })
          );
          return request.url ?? "/";
        },
        changeOrigin: true,
        rewrite: (path) => path.replace(LINUX_ENGINE_PATH_PATTERN, ""),
        target: "http://127.0.0.1:8767",
      },
    },
  },
});
