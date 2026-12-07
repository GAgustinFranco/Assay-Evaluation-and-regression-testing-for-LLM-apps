"use server";
// Records a blind per-case preference. The browser only sends "A", "B" or "tie"; which run was A
// is recomputed here from the same seeded order the page used, then stored as baseline/candidate.

import { refresh } from "next/cache";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { abOrder, choiceFromPick, parsePick } from "@/lib/compare.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";

export async function recordPreference(
  projectId: string,
  baselineId: string,
  candidateId: string,
  caseId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const pick = parsePick(textField(formData, "pick"));
  if (!pick) return failure("Choose A, B or tie.");
  const choice = choiceFromPick(pick, abOrder(baselineId, candidateId, caseId));
  const client = await getServerApiClient();
  const { data, error, response } = await client.PUT(
    "/projects/{project_id}/runs/{run_id}/compare/{baseline_id}/preferences/{case_id}",
    {
      params: { path: { project_id: projectId, run_id: candidateId, baseline_id: baselineId, case_id: caseId } },
      body: { choice },
    },
  );
  if (!data) return failure(apiErrorMessage(response.status, error));
  refresh();
  return success(pick === "tie" ? "Saved: tie." : `Saved: ${pick} is better.`);
}
