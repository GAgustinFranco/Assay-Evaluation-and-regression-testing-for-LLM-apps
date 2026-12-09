import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildPlaygroundRequest,
  createSseParser,
  formatCost,
  formatMs,
  readEventStream,
  templateVariables,
  type PlaygroundEvent,
} from "./playground.ts";

const DONE = {
  text: "Hi there",
  provider: "fake",
  model: "fake-model",
  input_tokens: 3,
  output_tokens: 2,
  latency_ms: 5,
  cost_usd: 0,
  ttft_ms: 1.5,
  total_ms: 9,
};

test("templateVariables lists placeholders once, in order", () => {
  assert.deepEqual(templateVariables("{{ q }} and {{ctx}} then {{ q }} and {single}"), ["q", "ctx"]);
});

test("buildPlaygroundRequest omits empty optional fields", () => {
  const base = {
    promptId: "",
    template: "Q: {{ q }}",
    variables: { q: "2+2" },
    system: " ",
    provider: "",
    model: "",
    temperature: "",
    maxTokens: "",
  };
  assert.deepEqual(buildPlaygroundRequest(base), {
    temperature: 0,
    variables: { q: "2+2" },
    template: "Q: {{ q }}",
  });
  assert.deepEqual(
    buildPlaygroundRequest({
      ...base,
      promptId: "p1",
      system: "Be brief",
      provider: "groq",
      model: " llama ",
      temperature: "0.7",
      maxTokens: "64",
    }),
    {
      temperature: 0.7,
      variables: { q: "2+2" },
      prompt_id: "p1",
      system: "Be brief",
      provider: "groq",
      model: "llama",
      max_tokens: 64,
    },
  );
  assert.equal(buildPlaygroundRequest({ ...base, provider: "openai" }).provider, undefined);
});

test("createSseParser handles events split across chunks and CRLF", () => {
  const parse = createSseParser();
  assert.deepEqual(parse('event: token\ndata: {"te'), []);
  assert.deepEqual(parse('xt": "Hel"}\n\nevent: token\r\ndata: {"text": "lo\\n"}\r\n\r\n'), [
    { type: "token", text: "Hel" },
    { type: "token", text: "lo\n" },
  ]);
  assert.deepEqual(parse(`event: done\ndata: ${JSON.stringify(DONE)}\n\n`), [
    { type: "done", result: DONE },
  ]);
  assert.deepEqual(parse('event: error\ndata: {"detail": "groq: HTTP 429", "retryable": true}\n\n'), [
    { type: "error", detail: "groq: HTTP 429" },
  ]);
  assert.deepEqual(parse(": comment\n\nevent: token\ndata: not-json\n\n"), []);
});

test("readEventStream decodes bytes as they arrive, including split UTF-8", async () => {
  const text = 'event: token\ndata: {"text": "olé"}\n\n' + `event: done\ndata: ${JSON.stringify(DONE)}`;
  const bytes = new TextEncoder().encode(text);
  const cut = bytes.indexOf(0xc3) + 1; // split inside the two-byte "é"
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes.slice(0, cut));
      controller.enqueue(bytes.slice(cut));
      controller.close();
    },
  });
  const events: PlaygroundEvent[] = [];
  await readEventStream(body, (event) => events.push(event));
  assert.deepEqual(events, [
    { type: "token", text: "olé" },
    { type: "done", result: DONE }, // the last event has no trailing blank line
  ]);
});

test("formatters", () => {
  assert.equal(formatCost(0), "$0 (free/local)");
  assert.equal(formatCost(0.0001234), "$0.000123");
  assert.equal(formatMs(null), "—");
  assert.equal(formatMs(42.4), "42 ms");
  assert.equal(formatMs(1530), "1.53 s");
});
