import { describe, expect, it } from "vitest";

import { updateJobEngineId } from "./database";

describe("hosted job recovery persistence", () => {
  it("rebinds the stable hosted job to the recovered Linux job", async () => {
    let sql = "";
    let bindings: unknown[] = [];
    const env = {
      CONTROL_DB: {
        prepare(statement: string) {
          sql = statement;
          return {
            bind(...values: unknown[]) {
              bindings = values;
              return {
                run() {
                  return Promise.resolve({ meta: { changes: 1 } });
                },
              };
            },
          };
        },
      },
    } as unknown as Env;

    await updateJobEngineId(env, {
      engineJobId: "linux-job-after-restart",
      jobId: "hosted-job-stable",
      updatedAt: "2026-07-20T17:45:00.000Z",
    });

    expect(sql).toContain("SET engine_job_id = ?, updated_at = ?");
    expect(sql).toContain("WHERE id = ?");
    expect(bindings).toEqual([
      "linux-job-after-restart",
      "2026-07-20T17:45:00.000Z",
      "hosted-job-stable",
    ]);
  });
});
