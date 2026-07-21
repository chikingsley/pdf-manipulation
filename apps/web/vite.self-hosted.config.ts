import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  build: {
    outDir: "dist/self-hosted",
    target: "es2024",
  },
  define: {
    "import.meta.env.VITE_HOSTED_LINUX_ENDPOINT":
      JSON.stringify("/linux-engine"),
  },
  optimizeDeps: {
    include: ["@embedpdf/pdfium", "pdf-lib"],
  },
  plugins: [react()],
});
