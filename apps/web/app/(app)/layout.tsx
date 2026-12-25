// Layout for every signed-in page. "(app)" is a route group: it groups routes under this layout
// without adding a URL segment.
import Link from "next/link";
import type { ReactNode } from "react";

import { getCurrentUser } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { BrandLockup } from "../_components/brand.tsx";
import { NavLinks } from "./nav-links.tsx";
import { ProjectSwitcher } from "./project-switcher.tsx";
import { ShellFrame } from "./shell-frame.tsx";
import { UserMenu } from "./user-menu.tsx";

export default async function AppLayout({ children }: { children: ReactNode }) {
  const [user, { projects, current }] = await Promise.all([getCurrentUser(), getProjectContext()]);
  return (
    <ShellFrame
      // The project comes first: it decides what every page below it shows.
      sidebar={
        <>
          <Link href="/" className="brand" aria-label="Assay home">
            <BrandLockup />
          </Link>
          {current && <ProjectSwitcher projects={projects} currentId={current.id} />}
          <NavLinks />
          <UserMenu email={user.email} />
        </>
      }
      topbar={
        <span className="topbar-project" translate="no" title={current?.name}>
          {current?.name ?? "Assay"}
        </span>
      }
    >
      {children}
    </ShellFrame>
  );
}
