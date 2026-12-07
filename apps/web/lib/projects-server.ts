// Server-only: resolves the project the signed-in user is working on.
import { cookies } from "next/headers";
import { cache } from "react";

import { getCurrentUser, getServerApiClient } from "./auth/server.ts";
import { PROJECT_COOKIE, listProjects, pickProject, type ProjectOption } from "./projects.ts";

export interface ProjectContext {
  projects: ProjectOption[];
  current: ProjectOption | null;
}

/** Cached per render, so the layout's switcher and the page share the same API calls. */
export const getProjectContext = cache(async (): Promise<ProjectContext> => {
  const [user, client, store] = await Promise.all([getCurrentUser(), getServerApiClient(), cookies()]);
  const projects = await listProjects(client, user.memberships);
  return { projects, current: pickProject(projects, store.get(PROJECT_COOKIE)?.value) };
});
