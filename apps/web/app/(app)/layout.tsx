// Layout for every signed-in page. "(app)" is a route group: it groups routes under this layout
// without adding a URL segment.
import type { ReactNode } from "react";

import { getCurrentUser } from "@/lib/auth/server.ts";

import { logout } from "../login/actions.ts";
import { NavLinks } from "./nav-links.tsx";

export default async function AppLayout({ children }: { children: ReactNode }) {
  const user = await getCurrentUser();
  return (
    <div className="shell">
      <aside className="sidebar">
        <p className="brand">Assay</p>
        <NavLinks />
      </aside>
      <div className="content">
        <header className="topbar">
          <span className="muted">{user.email}</span>
          <form action={logout}>
            <button type="submit" className="link-button">
              Sign out
            </button>
          </form>
        </header>
        <main>{children}</main>
      </div>
    </div>
  );
}
