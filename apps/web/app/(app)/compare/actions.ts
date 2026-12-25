"use server";
// Records a blind per-case preference, and tells who wrote each answer once one is stored.
// The browser only sends "A", "B" or "tie"; which run was A is recomputed here from the same seeded order
// the page used, then stored as baseline/candidate.

import { refresh } from "next/cache";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { abOrder, choiceFromPick, pairCases, parsePick, sharedRepetitions } from "@/lib/compare.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";

/** What stays hidden until the reviewer has picked. */
export interface RevealedSide {
  label: "A" | "B";
  role: "baseline" | "candidate";
  runId: string;
  model: string;
  /** One per shared repetition; null when the judge gave none. */
  judgeScores: (number | null)[];
  failedChecks: string[];
  errors: string[];
}

export type Reveal = { sides: RevealedSide[]; error?: undefined } | { sides?: undefined; error: string };

export async function recordPreference(
  projectId: string,
  baselineId: string,
  candidateId: string,
  caseId: string,
  /** Off when only unrated cases are listed: a new render would take the case away right after the click. */
  refreshPage: boolean,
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
  if (refreshPage) refresh();
  return success(pick === "tie" ? "Saved as a tie." : `Saved: ${pick} is better.`);
}

export async function revealCase(
  projectId: string,
  baselineId: string,
  candidateId: string,
  caseId: string,
): Promise<Reveal> {
  const client = await getServerApiClient();
  const path = { project_id: projectId, run_id: candidateId, baseline_id: baselineId };
  // Checked before anything else is read: without a stored pick there is no answer to give.
  const preferences = await client.GET("/projects/{project_id}/runs/{run_id}/compare/{baseline_id}/preferences", {
    params: { path },
  });
  if (!preferences.data) return { error: apiErrorMessage(preferences.response.status, preferences.error) };
  if (!preferences.data.some((preference) => preference.case_id === caseId)) return { error: "Pick an answer first." };

  const load = async (runId: string) => {
    const params = { path: { project_id: projectId, run_id: runId } };
    const [run, results] = await Promise.all([
      client.GET("/projects/{project_id}/runs/{run_id}", { params }),
      client.GET("/projects/{project_id}/runs/{run_id}/results", { params }),
    ]);
    return { run: run.data, results: (results.data ?? []).filter((result) => result.case_id === caseId) };
  };
  const [baseline, candidate] = await Promise.all([load(baselineId), load(candidateId)]);
  const [pair] = pairCases(baseline.results, candidate.results);
  if (!baseline.run || !candidate.run || !pair) return { error: "The runs could not be loaded. Try again." };

  const models = { baseline: baseline.run.model, candidate: candidate.run.model };
  const count = sharedRepetitions(pair);
  return {
    sides: abOrder(baselineId, candidateId, caseId).map((role, index) => {
      const results = pair[role].slice(0, count);
      const failed = results.flatMap((result) => result.checks.filter((check) => !check.passed));
      return {
        label: index === 0 ? "A" : "B",
        role,
        runId: role === "baseline" ? baselineId : candidateId,
        model: models[role],
        judgeScores: results.map((result) => result.judge_score ?? null),
        failedChecks: [...new Set(failed.map((check) => check.name))],
        errors: [...new Set(results.flatMap((result) => result.error ?? []))],
      };
    }),
  };
}
