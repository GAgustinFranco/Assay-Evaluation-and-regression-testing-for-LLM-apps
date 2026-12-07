const DEFAULT_API_URL = "http://localhost:8000";

/**
 * Base URL of the Assay API, without a trailing slash. Only the Next.js server talks to the API,
 * so API_URL (e.g. http://api:8000 inside compose) wins over the public URL.
 */
export function getApiBaseUrl(env: Record<string, string | undefined> = process.env): string {
  const raw = env.API_URL?.trim() || env.NEXT_PUBLIC_API_URL?.trim() || DEFAULT_API_URL;
  return raw.replace(/\/+$/, "");
}
