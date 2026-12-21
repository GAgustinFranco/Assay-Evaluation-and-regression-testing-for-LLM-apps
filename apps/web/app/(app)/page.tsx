import { getCurrentUser } from "@/lib/auth/server.ts";

import { PageHeader } from "../_components/page-header.tsx";

export default async function OverviewPage() {
  const user = await getCurrentUser();
  return (
    <>
      <PageHeader title="Overview" description="Your organizations and the role you have in each." />
      <h2>Your organizations</h2>
      <ul>
        {user.memberships.map((membership) => (
          <li key={membership.organization_id}>
            {membership.organization_name} <span className="muted">({membership.role})</span>
          </li>
        ))}
      </ul>
    </>
  );
}
