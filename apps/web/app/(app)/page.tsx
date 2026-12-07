import { getCurrentUser } from "@/lib/auth/server.ts";

export default async function OverviewPage() {
  const user = await getCurrentUser();
  return (
    <>
      <h1>Overview</h1>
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
