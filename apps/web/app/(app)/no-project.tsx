import { getCurrentUser } from "@/lib/auth/server.ts";

import { ActionForm } from "./action-form.tsx";
import { createProject } from "./project-actions.ts";

/** Shown by project-scoped pages when the user has no project yet. */
export async function NoProject() {
  const user = await getCurrentUser();
  const orgs = user.memberships.filter((membership) => membership.role !== "viewer");
  if (orgs.length === 0) {
    return <p className="muted">You have no projects, and no organization where you can create one.</p>;
  }
  return (
    <section className="card">
      <h2>Create your first project</h2>
      <ActionForm action={createProject} submitLabel="Create project">
        <label>
          Organization
          <select name="organization_id" required>
            {orgs.map((org) => (
              <option key={org.organization_id} value={org.organization_id}>
                {org.organization_name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Name
          <input name="name" required maxLength={200} />
        </label>
      </ActionForm>
    </section>
  );
}
