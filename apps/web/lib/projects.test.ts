import assert from "node:assert/strict";
import { test } from "node:test";

import { createApiClient } from "./api/client.ts";
import { groupProjects, listProjects, pickProject } from "./projects.ts";

const A = { id: "a", name: "Alpha", organizationName: "Org" };
const B = { id: "b", name: "Beta", organizationName: "Org" };

test("keeps an accessible selection, else falls back to the first project", () => {
  assert.equal(pickProject([A, B], "b"), B);
  assert.equal(pickProject([A, B], "gone"), A);
  assert.equal(pickProject([A, B], undefined), A);
  assert.equal(pickProject([], "a"), null);
});

test("lists projects of every organization, labelled with the organization", async () => {
  const fetch = async (input: RequestInfo | URL): Promise<Response> => {
    const url = (input as Request).url;
    const projects = url.includes("/organizations/o1/")
      ? [{ id: "a", organization_id: "o1", name: "Alpha" }]
      : [{ id: "b", organization_id: "o2", name: "Beta" }];
    return Response.json(projects);
  };
  const client = createApiClient({ baseUrl: "http://api.test", fetch });
  const memberships = [
    { organization_id: "o1", organization_name: "One", role: "owner" as const },
    { organization_id: "o2", organization_name: "Two", role: "viewer" as const },
  ];
  assert.deepEqual(await listProjects(client, memberships), [
    { id: "a", name: "Alpha", organizationName: "One" },
    { id: "b", name: "Beta", organizationName: "Two" },
  ]);
});

test("a failed request is an error, not an empty list of projects", async () => {
  const fetch = async (): Promise<Response> => Response.json({ detail: "boom" }, { status: 500 });
  const client = createApiClient({ baseUrl: "http://api.test", fetch });
  const memberships = [{ organization_id: "o1", organization_name: "One", role: "owner" as const }];
  await assert.rejects(listProjects(client, memberships), /HTTP 500/);
});

test("groups projects by organization and filters by either name", () => {
  const C = { id: "c", name: "Gamma", organizationName: "Other" };
  assert.deepEqual(groupProjects([A, C, B]), [
    { organizationName: "Org", projects: [A, B] },
    { organizationName: "Other", projects: [C] },
  ]);
  assert.deepEqual(groupProjects([A, B, C], " BETA "), [{ organizationName: "Org", projects: [B] }]);
  assert.deepEqual(groupProjects([A, B, C], "other"), [{ organizationName: "Other", projects: [C] }]);
  assert.deepEqual(groupProjects([A], "zzz"), []);
});
