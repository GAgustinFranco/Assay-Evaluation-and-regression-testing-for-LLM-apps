import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { PlaygroundForm, type SavedPrompt } from "./playground-form.tsx";

export default async function PlaygroundPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <PageHeader title="Playground" />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const { data: prompts = [] } = await client.GET("/projects/{project_id}/prompts", {
    params: { path: { project_id: current.id } },
  });
  // The latest version of each prompt, so the form can show its template and variable inputs.
  const versions = await Promise.all(
    prompts.map((prompt) =>
      client.GET("/projects/{project_id}/prompts/{prompt_id}/versions/{version}", {
        params: {
          path: { project_id: current.id, prompt_id: prompt.id, version: prompt.latest_version },
        },
      }),
    ),
  );
  const saved: SavedPrompt[] = prompts.flatMap((prompt, index) => {
    const version = versions[index]?.data;
    return version
      ? [{ id: prompt.id, name: prompt.name, version: version.version, template: version.template, variables: version.variables }]
      : [];
  });

  return (
    <>
      <PageHeader
        title="Playground"
        description="Try a prompt on a model and watch the tokens stream in. Nothing is saved; cost is an estimate at list prices (free tiers and local models cost nothing)."
      />
      <PlaygroundForm projectId={current.id} prompts={saved} />
    </>
  );
}
