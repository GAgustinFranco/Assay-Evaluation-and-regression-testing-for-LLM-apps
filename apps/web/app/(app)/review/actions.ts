"use server";
// Stores the current user's label for one result, then refreshes the page so the queue advances.
// A revisited item (`?result=` in the URL) redirects back to the next item without a label.

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";
import { parseLabel } from "@/lib/review.ts";

export async function recordLabel(
  projectId: string,
  runId: string,
  resultId: string,
  retest: boolean,
  /** Where to go next when an item was opened by its URL; otherwise the page finds the next one. */
  nextHref: string | null,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const label = parseLabel(textField(formData, "label"));
  if (!label) return failure("Choose correct, partial or incorrect.");
  const client = await getServerApiClient();
  const { data, error, response } = await client.PUT("/projects/{project_id}/runs/{run_id}/results/{result_id}/label", {
    params: {
      path: { project_id: projectId, run_id: runId, result_id: resultId },
    },
    body: { label, retest },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  if (nextHref) redirect(nextHref);
  refresh();
  return success(`Saved: ${label}.`);
}
