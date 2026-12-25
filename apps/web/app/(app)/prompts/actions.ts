"use server";
// Prompt mutations. Templates are sent untrimmed: whitespace can matter to a model.

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { failure, fieldFailure, saveFailure, success, textField, type FormState } from "@/lib/forms.ts";
import { checkTemplate, normalizeNewlines } from "@/lib/prompts.ts";

function templateField(formData: FormData): string {
  const value = formData.get("template");
  return typeof value === "string" ? normalizeNewlines(value) : "";
}

/** The error of a template the API would reject, or null. */
function templateFailure(template: string): FormState | null {
  const problem = template === "" ? "Enter a template." : checkTemplate(template).problem;
  return problem === null ? null : fieldFailure({ template: problem });
}

export async function createPrompt(
  projectId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const [name, template] = [textField(formData, "name"), templateField(formData)];
  if (name === "") return fieldFailure({ name: "Enter a name." });
  const invalid = templateFailure(template);
  if (invalid) return invalid;
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/prompts", {
    params: { path: { project_id: projectId } },
    body: {
      name,
      description: textField(formData, "description"),
      template,
    },
  });
  if (!data) return saveFailure(response.status, apiErrorMessage(response.status, error), "prompt");
  redirect(`/prompts/${data.id}`);
}

export async function updatePrompt(
  projectId: string,
  promptId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const name = textField(formData, "name");
  if (name === "") return fieldFailure({ name: "Enter a name." });
  const client = await getServerApiClient();
  const { data, error, response } = await client.PATCH("/projects/{project_id}/prompts/{prompt_id}", {
    params: { path: { project_id: projectId, prompt_id: promptId } },
    body: { name, description: textField(formData, "description") },
  });
  if (!data) return saveFailure(response.status, apiErrorMessage(response.status, error), "prompt");
  refresh();
  return success("Saved.");
}

export async function addPromptVersion(
  projectId: string,
  promptId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const template = templateField(formData);
  const invalid = templateFailure(template);
  if (invalid) return invalid;
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/prompts/{prompt_id}/versions", {
    params: { path: { project_id: projectId, prompt_id: promptId } },
    body: { template, note: textField(formData, "note") },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  // Land on the diff against the previous version, so the change is visible right away.
  redirect(`/prompts/${promptId}?version=${data.version}#changes`);
}
