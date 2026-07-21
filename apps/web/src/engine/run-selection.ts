import {
  type EditableTextRun,
  editableTextRunSchema,
} from "@pdf-manipulation/document-engine-contract";

function boundsDistance(left: EditableTextRun, right: EditableTextRun): number {
  return (
    Math.abs(left.bounds.left - right.bounds.left) +
    Math.abs(left.bounds.right - right.bounds.right) +
    Math.abs(left.bounds.top - right.bounds.top) +
    Math.abs(left.bounds.bottom - right.bounds.bottom)
  );
}

/**
 * Recover an edited run without assuming that opaque backend IDs survive a
 * rewrite. An ID is trusted only when its text still matches; otherwise the
 * closest run with the replacement text wins.
 */
export function resolvePreferredRun(
  runs: EditableTextRun[],
  preferred: EditableTextRun | undefined
): EditableTextRun | null {
  if (!preferred) {
    return null;
  }
  const exact = runs.find(
    (run) => run.id === preferred.id && run.text === preferred.text
  );
  if (exact) {
    return exact;
  }
  const textMatches = runs.filter((run) => run.text === preferred.text);
  if (textMatches.length === 0) {
    return null;
  }
  return textMatches.reduce((closest, candidate) =>
    boundsDistance(candidate, preferred) < boundsDistance(closest, preferred)
      ? candidate
      : closest
  );
}

export function operationPreferredRun(
  value: unknown
): EditableTextRun | undefined {
  const result = editableTextRunSchema.safeParse(value);
  return result.success ? result.data : undefined;
}
