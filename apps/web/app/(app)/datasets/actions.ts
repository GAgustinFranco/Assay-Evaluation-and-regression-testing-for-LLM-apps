"use server";
// Dataset mutations. The page binds projectId/datasetId (`action.bind(null, ...)`), so the browser
// only sends the form fields; the API still checks that the user may touch that project.

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { importCsv, parseImportMode } from "@/lib/datasets.ts";
import {
  failure,
  fieldFailure,
  parseHoldoutPercent,
  saveFailure,
  success,
  textField,
  type FieldErrors,
  type FormState,
} from "@/lib/forms.ts";
import { parseSampleForm, plural, sampleSummary, sampleTraces, type SampleOut } from "@/lib/online-eval.ts";

export async function createDataset(
  projectId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const holdout = parseHoldoutPercent(textField(formData, "holdout_percent"));
  const name = textField(formData, "name"); // trimmed, so "   " passes the browser's check but not this one
  if (name === "") return fieldFailure({ name: "Enter a name." });
  if (holdout === null) return fieldFailure({ holdout_percent: "Holdout must be between 0 and 50." });
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/datasets", {
    params: { path: { project_id: projectId } },
    body: {
      name,
      description: textField(formData, "description"),
      holdout_fraction: holdout,
      cases: [], // cases arrive later through CSV import (each import = a new version)
      checks: [],
    },
  });
  if (!data) return saveFailure(response.status, apiErrorMessage(response.status, error), "dataset");
  redirect(`/datasets/${data.id}`); // throws to navigate, so nothing after it runs
}

export async function updateDataset(
  projectId: string,
  datasetId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const name = textField(formData, "name");
  if (name === "") return fieldFailure({ name: "Enter a name." });
  const client = await getServerApiClient();
  const { data, error, response } = await client.PATCH("/projects/{project_id}/datasets/{dataset_id}", {
    params: { path: { project_id: projectId, dataset_id: datasetId } },
    body: { name, description: textField(formData, "description") },
  });
  if (!data) return saveFailure(response.status, apiErrorMessage(response.status, error), "dataset");
  refresh();
  return success("Saved.");
}

export async function importDatasetCsv(
  projectId: string,
  datasetId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  // Always a File, also for pasted rows: a plain text field would have its line breaks rewritten on the way.
  const file = formData.get("csv");
  const csv = file instanceof File ? await file.text() : "";
  const client = await getServerApiClient();
  const result = await importCsv(client, {
    projectId,
    datasetId,
    csv,
    mode: parseImportMode(formData.get("mode")),
    note: textField(formData, "note"),
  });
  if (!result.ok) return failure(result.error, result.rowErrors);
  refresh();
  return success(`Imported as v${result.version.version}, which has ${plural(result.version.case_count, "case")}.`);
}

/** The sample panel's state: like FormState, plus the last sample (preview or created). */
export interface SampleState {
  error: string | null;
  message: string | null;
  result: SampleOut | null;
  fieldErrors?: FieldErrors;
}

export async function sampleProductionTraces(
  projectId: string,
  datasetId: string,
  _previous: SampleState,
  formData: FormData,
): Promise<SampleState> {
  const parsed = parseSampleForm(formData);
  if (!parsed.ok) return { error: null, message: null, result: null, fieldErrors: { [parsed.field]: parsed.error } };
  const client = await getServerApiClient();
  const sampled = await sampleTraces(client, { projectId, datasetId, body: parsed.body });
  if (!sampled.ok) return { error: sampled.error, message: null, result: null };
  if (sampled.result.version) refresh(); // a new version: reload the versions and cases tables
  return { error: null, message: sampleSummary(sampled.result), result: sampled.result };
}
