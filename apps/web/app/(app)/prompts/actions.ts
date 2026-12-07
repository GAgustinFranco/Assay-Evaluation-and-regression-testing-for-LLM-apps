"use server";
// Prompt mutations. Templates are sent untrimmed: whitespace can matter to a model.

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";

function templateField(formData: FormData): string {
  const value = formData.get("template");
  return typeof value === "string" ? value : "";
}

export async function createPrompt(
  projectId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/prompts", {
    params: { path: { project_id: projectId } },
    body: {
      name: textField(formData, "name"),
      description: textField(formData, "description"),
      template: templateField(formData),
    },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  redirect(`/prompts/${data.id}`);
}

export async function updatePrompt(
  projectId: string,
  promptId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const client = await getServerApiClient();
  const { data, error, response } = await client.PATCH("/projects/{project_id}/prompts/{prompt_id}", {
    params: { path: { project_id: projectId, prompt_id: promptId } },
    body: { name: textField(formData, "name"), description: textField(formData, "description") },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  refresh();
  return success("Saved.");
}

export async function addPromptVersion(
  projectId: string,
  promptId: string,
  _previous: FormState,
  formData: FormData,
): Promise<FormState> {
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/projects/{project_id}/prompts/{prompt_id}/versions", {
    params: { path: { project_id: projectId, prompt_id: promptId } },
    body: { template: templateField(formData), note: textField(formData, "note") },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  // Land on the diff against the previous version, so the change is visible right away.
  redirect(`/prompts/${promptId}?version=${data.version}&from=${data.version - 1}&to=${data.version}`);
}
