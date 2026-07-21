import { readFile } from "node:fs/promises";

interface NamedBinding {
  binding?: string;
  class_name?: string;
  name?: string;
}

interface DeployConfig {
  assets?: NamedBinding;
  containers?: NamedBinding[];
  d1_databases?: NamedBinding[];
  durable_objects?: { bindings?: NamedBinding[] };
  main?: string;
  name?: string;
  r2_buckets?: NamedBinding[];
  ratelimits?: NamedBinding[];
  secrets?: { required?: string[] };
  workflows?: NamedBinding[];
}

const configPath = new URL(
  "../dist/pdf_manipulation_web/wrangler.json",
  import.meta.url
);
const config = JSON.parse(await readFile(configPath, "utf8")) as DeployConfig;

function requireBinding(condition: unknown, description: string): void {
  if (!condition) {
    throw new Error(`Emitted Worker config is missing ${description}`);
  }
}

requireBinding(config.name === "pdf-manipulation-web", "the Worker name");
requireBinding(config.main === "index.js", "the Worker entrypoint");
requireBinding(config.assets?.binding === "ASSETS", "the static asset binding");
requireBinding(
  config.containers?.[0]?.class_name === "PdfLinuxContainer",
  "the Linux Container"
);
requireBinding(
  config.durable_objects?.bindings?.[0]?.class_name === "PdfLinuxContainer",
  "the Container Durable Object"
);
requireBinding(
  config.d1_databases?.[0]?.binding === "CONTROL_DB",
  "the D1 control database"
);
requireBinding(
  config.r2_buckets?.[0]?.binding === "ARTIFACTS",
  "the R2 artifact bucket"
);
requireBinding(
  config.workflows?.[0]?.binding === "PDF_JOB_WORKFLOW",
  "the job Workflow"
);
requireBinding(
  config.ratelimits?.some(({ name }) => name === "API_RATE_LIMITER"),
  "the API rate limiter"
);
requireBinding(
  config.ratelimits?.some(({ name }) => name === "JOB_RATE_LIMITER"),
  "the job rate limiter"
);
requireBinding(
  config.secrets?.required?.includes("ARTIFACT_SIGNING_KEY"),
  "the artifact signing secret declaration"
);

process.stdout.write(
  "Validated the emitted hosted Worker and all required bindings.\n"
);
