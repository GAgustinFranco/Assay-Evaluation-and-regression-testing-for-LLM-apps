import type { Metadata } from "next";

import { expectData } from "@/lib/api/data.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { PLAYGROUND_DESCRIPTION } from "./copy.tsx";
import { PlaygroundForm, type SavedPrompt } from "./playground-form.tsx";

export const metadata: Metadata = { title: "Playground · Assay" };

export default async function PlaygroundPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <PageHeader title="Playground" description={PLAYGROUND_DESCRIPTION} />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const prompts = expectData(
    await client.GET("/projects/{project_id}/prompts", { params: { path: { project_id: current.id } } }),
  );
  // The latest version of each prompt, so the form can show its template and variable inputs.
  const saved: SavedPrompt[] = await Promise.all(
    prompts.map(async ({ id, name, latest_version }) => {
      const { version, template, variables } = expectData(
        await client.GET("/projects/{project_id}/prompts/{prompt_id}/versions/{version}", {
          params: { path: { project_id: current.id, prompt_id: id, version: latest_version } },
        }),
      );
      return { id, name, version, template, variables };
    }),
  );

  return (
    <>
      <PageHeader title="Playground" description={PLAYGROUND_DESCRIPTION} />
      {/* The key drops typed text and output when the project changes: they belong to the other project. */}
      <PlaygroundForm key={current.id} projectId={current.id} prompts={saved} />
    </>
  );
}
