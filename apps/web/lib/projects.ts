// Which project the datasets/prompts pages work on. The choice lives in a plain cookie (it is not a
// secret), but it is always checked against the projects the API says the user can see.
import type { ApiClient, Schemas } from "./api/client.ts";

export const PROJECT_COOKIE = "assay_project";

export interface ProjectOption {
  id: string;
  name: string;
  organizationName: string;
}

/** The selected project if the user can still access it, else the first one (or null). */
export function pickProject(
  projects: readonly ProjectOption[],
  selectedId: string | undefined,
): ProjectOption | null {
  return projects.find((project) => project.id === selectedId) ?? projects[0] ?? null;
}

/** Every project of every organization the user belongs to, labelled with its organization. */
export async function listProjects(
  client: ApiClient,
  memberships: readonly Schemas["MembershipOut"][],
): Promise<ProjectOption[]> {
  // Promise.all runs the per-organization requests in parallel instead of one after another.
  const perOrg = await Promise.all(
    memberships.map(async (membership) => {
      const { data, response } = await client.GET("/organizations/{org_id}/projects", {
        params: { path: { org_id: membership.organization_id } },
      });
      // "No projects" would offer to create one. A failed request must not look like that.
      if (!data) throw new Error(`The API answered HTTP ${response.status}`);
      return data.map((project) => ({
        id: project.id,
        name: project.name,
        organizationName: membership.organization_name,
      }));
    }),
  );
  return perOrg.flat();
}

export interface ProjectGroup {
  organizationName: string;
  projects: ProjectOption[];
}

/** Projects whose own or organization name contains the query, under one heading per organization. */
export function groupProjects(projects: readonly ProjectOption[], query = ""): ProjectGroup[] {
  const needle = query.trim().toLowerCase();
  const groups = new Map<string, ProjectOption[]>(); // a Map keeps insertion order
  for (const project of projects) {
    if (!`${project.organizationName} ${project.name}`.toLowerCase().includes(needle)) continue;
    const group = groups.get(project.organizationName);
    if (group) group.push(project);
    else groups.set(project.organizationName, [project]);
  }
  return [...groups].map(([organizationName, items]) => ({ organizationName, projects: items }));
}
