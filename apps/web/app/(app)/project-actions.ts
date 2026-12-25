"use server";

import { refresh } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { safeNextPath } from "@/lib/auth/tokens.ts";
import { failure, success, textField, type FormState } from "@/lib/forms.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { PROJECT_COOKIE } from "@/lib/projects.ts";

async function rememberProject(projectId: string): Promise<void> {
  const store = await cookies();
  store.set(PROJECT_COOKIE, projectId, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 24 * 365,
  });
}

export async function selectProject(formData: FormData): Promise<void> {
  const projectId = textField(formData, "project_id");
  const { projects } = await getProjectContext();
  if (!projects.some((project) => project.id === projectId)) return; // not one of the user's
  await rememberProject(projectId);
  // Sent by the switcher when the open page only exists in the old project.
  if (formData.has("next")) redirect(safeNextPath(formData.get("next")));
  refresh();
}

export async function createProject(_previous: FormState, formData: FormData): Promise<FormState> {
  const orgId = textField(formData, "organization_id");
  const name = textField(formData, "name");
  if (!orgId || !name) return failure("Choose an organization and enter a name.");
  const client = await getServerApiClient();
  const { data, error, response } = await client.POST("/organizations/{org_id}/projects", {
    params: { path: { org_id: orgId } },
    body: { name },
  });
  if (!data) return failure(apiErrorMessage(response.status, error));
  await rememberProject(data.id);
  refresh();
  return success(`Project "${data.name}" created.`);
}
