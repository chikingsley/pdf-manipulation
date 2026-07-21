import {
  WorkflowEntrypoint,
  type WorkflowEvent,
  type WorkflowStep,
} from "cloudflare:workers";
import {
  type EngineJob,
  jobSchema,
  operationRequestSchema,
} from "@pdf-manipulation/document-engine-contract";

import { jobForOwner, updateJobEngineId, updateJobSnapshot } from "./database";
import {
  archiveCurrentDocument,
  archiveDerivedDocuments,
  engineFetch,
  ensureAssetLoaded,
  ensureOwnedDocumentLoaded,
  referencedIds,
} from "./engine";
import type { JobRecord, PdfJobWorkflowParams } from "./records";

const MAX_POLLS = 900;
const TERMINAL_STATUSES: ReadonlySet<JobRecord["status"]> = new Set([
  "canceled",
  "failed",
  "succeeded",
] satisfies JobRecord["status"][]);

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

async function fetchJob(
  env: Env,
  actorId: string,
  engineJobId: string
): Promise<EngineJob | null> {
  const response = await engineFetch(env, actorId, `/v1/jobs/${engineJobId}`);
  if (response.status === 404) {
    response.body?.cancel();
    return null;
  }
  if (!response.ok) {
    const message = await response.text();
    throw new Error(
      `Linux job poll failed (${response.status}): ${message.slice(0, 500)}`
    );
  }
  return jobSchema.parse(await response.json());
}

function hostedJobSnapshot(job: EngineJob, hostedJobId: string): EngineJob {
  return job.id === hostedJobId ? job : { ...job, id: hostedJobId };
}

async function recoverMissingJob(
  env: Env,
  params: PdfJobWorkflowParams
): Promise<EngineJob> {
  const record = await jobForOwner(env, params.actorId, params.hostedJobId);
  const request = operationRequestSchema.parse(JSON.parse(record.request_json));
  await ensureOwnedDocumentLoaded(env, params.actorId, params.documentId);
  const references = referencedIds(request as Record<string, unknown>);
  await Promise.all([
    ...references.documentIds.map((documentId) =>
      ensureOwnedDocumentLoaded(env, params.actorId, documentId)
    ),
    ...references.assetIds.map((assetId) =>
      ensureAssetLoaded(env, params.actorId, assetId)
    ),
  ]);
  const response = await engineFetch(
    env,
    params.actorId,
    `/v1/documents/${params.documentId}/jobs`,
    {
      body: JSON.stringify({
        ...request,
        idempotencyKey: `hosted-recovery:${params.hostedJobId}`,
      }),
      headers: { "Content-Type": "application/json" },
      method: "POST",
    }
  );
  if (!response.ok) {
    const message = await response.text();
    throw new Error(
      `Linux job recovery failed (${response.status}): ${message.slice(0, 500)}`
    );
  }
  const recovered = jobSchema.parse(await response.json());
  await updateJobEngineId(env, {
    engineJobId: recovered.id,
    jobId: params.hostedJobId,
    updatedAt: new Date().toISOString(),
  });
  return recovered;
}

function parsePollResult(value: string): {
  engineJobId: string;
  snapshot: EngineJob;
} {
  const parsed = JSON.parse(value) as {
    engineJobId?: unknown;
    snapshot?: unknown;
  };
  if (typeof parsed.engineJobId !== "string") {
    throw new Error("Hosted workflow poll returned no Linux job identifier");
  }
  return {
    engineJobId: parsed.engineJobId,
    snapshot: jobSchema.parse(parsed.snapshot),
  };
}

function jobStatus(job: EngineJob): JobRecord["status"] {
  return job.status;
}

export class PdfJobWorkflow extends WorkflowEntrypoint<
  Env,
  PdfJobWorkflowParams
> {
  override async run(
    event: WorkflowEvent<PdfJobWorkflowParams>,
    step: WorkflowStep
  ): Promise<EngineJob> {
    const params = event.payload;
    const { engineJobId: initialEngineJobId } = params;
    let engineJobId = initialEngineJobId;
    let latest: EngineJob | null = null;
    try {
      for (let attempt = 0; attempt < MAX_POLLS; attempt += 1) {
        // biome-ignore lint/performance/noAwaitInLoops: A durable poll must finish before the next Workflow step is scheduled.
        const snapshotJson = await step.do(
          `poll-linux-job-${attempt}`,
          {
            retries: { backoff: "exponential", delay: "1 second", limit: 5 },
            timeout: "1 minute",
          },
          async () => {
            const engineSnapshot =
              (await fetchJob(this.env, params.actorId, engineJobId)) ??
              (await recoverMissingJob(this.env, params));
            const snapshot = hostedJobSnapshot(
              engineSnapshot,
              params.hostedJobId
            );
            if (snapshot.status !== "succeeded") {
              await updateJobSnapshot(this.env, {
                jobId: params.hostedJobId,
                resultJson: JSON.stringify(snapshot),
                status: jobStatus(snapshot),
                updatedAt: new Date().toISOString(),
              });
            }
            return JSON.stringify({
              engineJobId: engineSnapshot.id,
              snapshot,
            });
          }
        );
        const polled = parsePollResult(snapshotJson);
        ({ engineJobId, snapshot: latest } = polled);
        if (TERMINAL_STATUSES.has(jobStatus(latest))) {
          if (latest.status === "succeeded") {
            const succeeded = latest;
            await step.do(
              "archive-succeeded-job-documents",
              {
                retries: {
                  backoff: "exponential",
                  delay: "2 seconds",
                  limit: 5,
                },
                timeout: "5 minutes",
              },
              async () => {
                await archiveCurrentDocument(
                  this.env,
                  params.actorId,
                  succeeded.result?.document,
                  params.expiresAt
                );
                await archiveDerivedDocuments(
                  this.env,
                  params.actorId,
                  succeeded,
                  params.expiresAt
                );
              }
            );
            await step.do("publish-succeeded-job-snapshot", async () => {
              await updateJobSnapshot(this.env, {
                jobId: params.hostedJobId,
                resultJson: JSON.stringify(succeeded),
                status: "succeeded",
                updatedAt: new Date().toISOString(),
              });
            });
          }
          return latest;
        }
        await step.sleep(`wait-for-linux-job-${attempt}`, "2 seconds");
      }
      throw new Error("Linux job exceeded the 30-minute hosted workflow limit");
    } catch (error) {
      const now = new Date().toISOString();
      const message = errorMessage(error);
      const failed: EngineJob = latest
        ? {
            ...latest,
            error: {
              code: "hosted_workflow_failed",
              message,
              retryable: false,
            },
            status: "failed",
            updatedAt: now,
          }
        : {
            artifacts: [],
            createdAt: now,
            error: {
              code: "hosted_workflow_failed",
              message,
              retryable: false,
            },
            id: params.hostedJobId,
            progress: {
              completed: 0,
              message: "Hosted workflow failed",
              phase: "queued",
              total: 1,
              unit: "steps",
            },
            request: {
              capability: "document.export",
              contractVersion: "0.9.0",
              documentId: params.documentId,
              expectedArtifacts: [],
              input: { format: "pdf" },
              quality: "reference",
              requestId: params.hostedJobId,
              signaturePolicy: "reject",
              sourceSha256: "0".repeat(64),
            },
            status: "failed",
            updatedAt: now,
            warnings: [],
          };
      await step.do("record-hosted-workflow-failure", async () => {
        await updateJobSnapshot(this.env, {
          errorJson: JSON.stringify(failed.error),
          jobId: params.hostedJobId,
          resultJson: JSON.stringify(failed),
          status: "failed",
          updatedAt: now,
        });
      });
      return failed;
    }
  }
}
