"use server";
// Run mutations: start a run (then open its page) and cancel one that is still in progress.

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";
import { parseRunForm } from "@/lib/runs.ts";

export async function createRun(projectId: string, _previous: FormState, formData: FormData): Promise<FormState> {
  const parsed = parseRunForm({
    dataset_id: textField(formData, "dataset_id"),
    dataset_version: textField(formData, "dataset_version"),
    prompt_id: textField(formData, "prompt_id"),
    prompt_version: textField(formData, "prompt_version"),
    model: textField(formData, "model"),
    temperature: textField(formData, "temperature"),
    repetitions: textField(formData, "repetitions"),
    rubric_id: textField(formData, "rubric_id"),
  });
  if (!parsed.ok) return failure(parsed.error);
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/runs", {
    params: { path: { project_id: projectId } },
    body: parsed.body,
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  redirect(`/runs/${data.id}`);
}

export async function cancelRun(projectId: string, runId: string): Promise<FormState> {
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/runs/{run_id}/cancel", {
    params: { path: { project_id: projectId, run_id: runId } },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  refresh();
  return success("Run cancelled.");
}
