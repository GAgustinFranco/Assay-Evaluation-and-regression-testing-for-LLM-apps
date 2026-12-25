import { getCurrentUser } from "@/lib/auth/server.ts";

import { ActionForm } from "./action-form.tsx";
import { Field } from "./field.tsx";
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
      <ActionForm action={createProject} submitLabel="Create project" pendingLabel="Creating…">
        <Field
          as="select"
          label="Organization"
          name="organization_id"
          noun="organization"
          required
          options={orgs.map((org) => ({ value: org.organization_id, label: org.organization_name }))}
        />
        <Field label="Name" name="name" noun="name" required maxLength={200} />
      </ActionForm>
    </section>
  );
}
