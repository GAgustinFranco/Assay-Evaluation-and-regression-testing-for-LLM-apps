// Same-origin relay for the playground's SSE stream. The access token lives in an httpOnly
// cookie that browser JavaScript cannot read, so the browser POSTs here and this Route Handler
// forwards the request to the API with the Authorization header, piping the response body
// back untouched (no buffering), so tokens reach the page as the model produces them.
import { cookies } from "next/headers";

import { getApiBaseUrl } from "@/lib/api-url.ts";
import { ACCESS_COOKIE } from "@/lib/auth/tokens.ts";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function POST(request: Request): Promise<Response> {
  const projectId = new URL(request.url).searchParams.get("project") ?? "";
  if (!UUID.test(projectId)) return Response.json({ detail: "Invalid project" }, { status: 400 });
  const token = (await cookies()).get(ACCESS_COOKIE)?.value;
  if (!token) return Response.json({ detail: "Not authenticated" }, { status: 401 });

  let upstream: Response;
  try {
    upstream = await fetch(`${getApiBaseUrl()}/projects/${projectId}/playground/stream`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: await request.text(),
      // When the user presses Stop (or leaves), the browser aborts; aborting the upstream fetch
      // closes the API connection, which cancels the generation there too.
      signal: request.signal,
      cache: "no-store",
    });
  } catch {
    // Also reached when the browser aborts first; then nobody reads this answer.
    return Response.json({ detail: "The API did not answer. Check that it is running, then try again." }, { status: 502 });
  }

  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
