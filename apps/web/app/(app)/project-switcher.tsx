"use client";

import { startTransition, useOptimistic, useState } from "react";

import { sectionPath } from "@/lib/nav.ts";
import { groupProjects, type ProjectOption } from "@/lib/projects.ts";

import { Menu } from "./menu.tsx";
import { selectProject } from "./project-actions.ts";

/** Up to this many projects the list is quicker to read than to filter. */
const FILTER_FROM = 8;

export function ProjectSwitcher({ projects, currentId }: { projects: ProjectOption[]; currentId: string }) {
  // useOptimistic shows the new choice at once, and falls back to currentId when the action ends.
  const [shownId, setShownId] = useOptimistic(currentId);
  const [query, setQuery] = useState("");
  const shown = projects.find((project) => project.id === shownId);
  if (!shown) return null;

  const label = (
    <span className="project-switcher-text" translate="no">
      <span className="visually-hidden">Project: </span>
      <span className="project-switcher-name" title={shown.name}>
        {shown.name}
      </span>
      <span className="visually-hidden">, </span>
      <span className="project-switcher-org" title={shown.organizationName}>
        {shown.organizationName}
      </span>
    </span>
  );
  // Nothing to switch to: say where the user is, without a button that does nothing.
  if (projects.length === 1) return <div className="project-switcher project-switcher-static">{label}</div>;

  const groups = groupProjects(projects, query);

  const choose = (id: string) => {
    if (id === shownId) return;
    // Optimistic updates only live inside a transition; it stays pending until the action has finished.
    startTransition(async () => {
      setShownId(id);
      const formData = new FormData();
      formData.set("project_id", id);
      // A run or dataset page belongs to the old project: go to its section's list instead.
      const section = sectionPath(window.location.pathname);
      if (section !== window.location.pathname + window.location.search) formData.set("next", section);
      await selectProject(formData);
    });
  };

  return (
    <Menu
      className="project-switcher"
      busy={shownId !== currentId}
      trigger={
        <>
          {label}
          <svg className="icon" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
            <path d="M3.5 4.5 6 2l2.5 2.5M3.5 7.5 6 10l2.5-2.5" />
          </svg>
        </>
      }
    >
      {projects.length > FILTER_FROM && (
        <input
          type="search"
          className="project-filter"
          placeholder="Find a project…"
          aria-label="Find a project"
          autoComplete="off"
          spellCheck={false}
          data-autofocus
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      <div className="project-list" translate="no">
        {groups.map((group) => (
          <div key={group.organizationName} role="group" aria-label={group.organizationName}>
            <p className="menu-caption" aria-hidden="true" title={group.organizationName}>
              {group.organizationName}
            </p>
            {group.projects.map((project) => (
              <button
                key={project.id}
                type="button"
                className="menu-item"
                data-menu-item
                data-menu-close
                aria-current={project.id === shownId || undefined}
                title={project.name}
                onClick={() => {
                  setQuery("");
                  choose(project.id);
                }}
              >
                <span className="menu-item-text">{project.name}</span>
                <svg className="icon" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
                  <path d="m2.5 6.5 2.5 2.5 4.5-6" />
                </svg>
              </button>
            ))}
          </div>
        ))}
      </div>
      <p className="project-filter-empty" role="status">
        {groups.length === 0 && `No project matches “${query.trim()}”.`}
      </p>
    </Menu>
  );
}
