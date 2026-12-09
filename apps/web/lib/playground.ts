// Streaming playground helpers: build the request, and read the API's Server-Sent Events.
// EventSource cannot POST or send an Authorization header, so the page uses fetch and reads
// `response.body` (a ReadableStream of bytes) with the small SSE parser below.
import type { Schemas } from "./api/client.ts";

export type PlaygroundRequest = Schemas["PlaygroundRequest"];
export type ProviderName = NonNullable<PlaygroundRequest["provider"]>;

export const PROVIDERS: readonly ProviderName[] = ["fake", "ollama", "gemini", "groq"];

/** Final `done` event: the full generation plus wall-clock time to first token and in total. */
export interface PlaygroundResult {
  text: string;
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  cost_usd: number;
  ttft_ms: number | null;
  total_ms: number;
}

export type PlaygroundEvent =
  | { type: "token"; text: string }
  | { type: "done"; result: PlaygroundResult }
  | { type: "error"; detail: string };

const PLACEHOLDER = /\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}/g;

/** `{{ name }}` variables in order of first appearance (same syntax as the API). */
export function templateVariables(template: string): string[] {
  const names: string[] = [];
  for (const match of template.matchAll(PLACEHOLDER)) {
    const name = match[1] as string;
    if (!names.includes(name)) names.push(name);
  }
  return names;
}

export interface PlaygroundInput {
  promptId: string; // "" = ad-hoc template
  template: string;
  variables: Record<string, string>;
  system: string;
  provider: string; // "" = the API's LLM_PROVIDER
  model: string;
  temperature: string;
  maxTokens: string;
}

/** Request body from form values: empty optional fields are left out so API defaults apply. */
export function buildPlaygroundRequest(input: PlaygroundInput): PlaygroundRequest {
  const temperature = input.temperature.trim() === "" ? 0 : Number(input.temperature);
  const body: PlaygroundRequest = { temperature, variables: input.variables };
  if (input.promptId) body.prompt_id = input.promptId;
  else body.template = input.template;
  if (input.system.trim()) body.system = input.system;
  if ((PROVIDERS as readonly string[]).includes(input.provider)) {
    body.provider = input.provider as ProviderName;
  }
  if (input.model.trim()) body.model = input.model.trim();
  if (input.maxTokens.trim()) body.max_tokens = Number(input.maxTokens);
  return body;
}

function toEvent(name: string, data: string): PlaygroundEvent | null {
  let payload: unknown;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (typeof payload !== "object" || payload === null) return null;
  const record = payload as Record<string, unknown>;
  if (name === "token" && typeof record.text === "string") return { type: "token", text: record.text };
  if (name === "done") return { type: "done", result: record as unknown as PlaygroundResult };
  if (name === "error") return { type: "error", detail: String(record.detail ?? "Provider error") };
  return null;
}

/**
 * Incremental SSE parser: feed it text chunks as they arrive (a chunk may end mid-line or
 * mid-event); it returns the events completed so far. Events end with a blank line.
 */
export function createSseParser(): (chunk: string) => PlaygroundEvent[] {
  let buffer = "";
  return (chunk) => {
    buffer += chunk.replace(/\r\n?/g, "\n");
    const events: PlaygroundEvent[] = [];
    let end = buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let name = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      const event = toEvent(name, data.join("\n"));
      if (event) events.push(event);
      end = buffer.indexOf("\n\n");
    }
    return events;
  };
}

/** Reads an SSE byte stream to the end, calling `onEvent` for each event as it completes. */
export async function readEventStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: PlaygroundEvent) => void,
): Promise<void> {
  const parse = createSseParser();
  const decoder = new TextDecoder(); // `stream: true` keeps multi-byte characters split across chunks intact
  const reader = body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    for (const event of parse(decoder.decode(value, { stream: true }))) onEvent(event);
  }
  for (const event of parse(decoder.decode() + "\n\n")) onEvent(event);
}

export function formatCost(usd: number): string {
  return usd === 0 ? "$0 (free/local)" : `$${usd.toFixed(6)}`;
}

export function formatMs(ms: number | null): string {
  if (ms === null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms)} ms`;
}
