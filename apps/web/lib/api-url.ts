const DEFAULT_API_URL = "http://localhost:8000";

/** Base URL of the Assay API, without a trailing slash. */
export function getApiBaseUrl(env: Record<string, string | undefined> = process.env): string {
  const raw = env.NEXT_PUBLIC_API_URL?.trim() || DEFAULT_API_URL;
  return raw.replace(/\/+$/, "");
}
