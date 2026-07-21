import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

import { z } from "zod";

import {
  CONTRACT_SCHEMA_CATALOG,
  DOCUMENT_ENGINE_CONTRACT_VERSION,
} from "../src/schemas";

const outputDirectory = path.resolve(import.meta.dir, "../schemas");

await mkdir(outputDirectory, { recursive: true });

await Promise.all(
  Object.entries(CONTRACT_SCHEMA_CATALOG).map(([name, schema]) => {
    const generated = z.toJSONSchema(schema, {
      io: "output",
      target: "draft-2020-12",
      unrepresentable: "throw",
    });
    const output = {
      $id: `https://pdf-workbench.dev/schemas/${DOCUMENT_ENGINE_CONTRACT_VERSION}/${name}.schema.json`,
      ...generated,
      title: `PDF Workbench ${name} contract`,
    };
    return writeFile(
      path.join(outputDirectory, `${name}.schema.json`),
      `${JSON.stringify(output, null, 2)}\n`
    );
  })
);
