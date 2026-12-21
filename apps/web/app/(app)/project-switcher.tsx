"use client";

import type { ProjectOption } from "@/lib/projects.ts";

import { selectProject } from "./project-actions.ts";

export function ProjectSwitcher({ projects, currentId }: { projects: ProjectOption[]; currentId: string }) {
  return (
    <form action={selectProject} className="project-switcher">
      <label>
        <span className="project-switcher-label">Project</span>
        {/* requestSubmit sends the form as if its submit button was clicked. */}
        <select
          name="project_id"
          defaultValue={currentId}
          onChange={(event) => event.currentTarget.form?.requestSubmit()}
        >
          {projects.map((project) => (
            <option key={project.id} value={project.id}>
              {project.organizationName} / {project.name}
            </option>
          ))}
        </select>
      </label>
    </form>
  );
}
