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
      const { data } = await client.GET("/organizations/{org_id}/projects", {
        params: { path: { org_id: membership.organization_id } },
      });
      return (data ?? []).map((project) => ({
        id: project.id,
        name: project.name,
        organizationName: membership.organization_name,
      }));
    }),
  );
  return perOrg.flat();
}
