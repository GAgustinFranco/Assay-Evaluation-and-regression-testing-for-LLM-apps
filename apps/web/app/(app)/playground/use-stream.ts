"use client";
// One playground run at a time: sends the request, collects the tokens and says how it ended.
import { useEffect, useRef, useState } from "react";

import {
  reachedLimit,
  readEventStream,
  requestProblem,
  type PlaygroundRequest,
  type PlaygroundResult,
} from "@/lib/playground.ts";

/** How often new text is painted. Fast models send hundreds of tokens per second. */
const PAINT_MS = 50;

export type Ending =
  | { kind: "stopped" }
  /** The connection closed before the final event: the text may be incomplete. */
  | { kind: "cut" }
  /** The model stopped because it used all the tokens it was allowed. */
  | { kind: "limit"; maxTokens: number }
  | { kind: "session" }
  | { kind: "error"; detail: string; retryable: boolean };

export interface StreamState {
  /** "waiting" = sent, no token yet. */
  phase: "idle" | "waiting" | "streaming" | "completed" | "stopped" | "failed";
  text: string;
  result: PlaygroundResult | null;
  ending: Ending | null;
}

const IDLE: StreamState = { phase: "idle", text: "", result: null, ending: null };

export const isRunning = ({ phase }: StreamState) => phase === "waiting" || phase === "streaming";

export function useStream(projectId: string) {
  const [state, setState] = useState<StreamState>(IDLE);
  const controllerRef = useRef<AbortController | null>(null);

  // Leaving the page also stops the model, which would keep using quota for nobody.
  useEffect(() => () => controllerRef.current?.abort(), []);

  async function start(body: PlaygroundRequest) {
    if (controllerRef.current) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setState({ ...IDLE, phase: "waiting" });

    let text = "";
    let paint: ReturnType<typeof setTimeout> | undefined;
    const finish = (phase: StreamState["phase"], ending: Ending | null, result: PlaygroundResult | null = null) => {
      clearTimeout(paint);
      controllerRef.current = null;
      setState({ phase, text, result, ending });
    };

    try {
      const response = await fetch(`/playground/stream?project=${encodeURIComponent(projectId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      const type = response.headers.get("content-type") ?? "";
      if (!response.ok || response.redirected || !type.startsWith("text/event-stream") || !response.body) {
        const payload: unknown = type.includes("json") ? await response.json() : null;
        const detail = requestProblem(response.status, response.redirected, payload);
        finish("failed", detail === null ? { kind: "session" } : { kind: "error", detail, retryable: false });
        return;
      }

      let result: PlaygroundResult | null = null;
      let error: Ending | null = null;
      await readEventStream(response.body, (event) => {
        if (event.type === "done") result = event.result;
        else if (event.type === "error") error = { kind: "error", detail: event.detail, retryable: event.retryable };
        else {
          text += event.text;
          paint ??= setTimeout(() => {
            paint = undefined;
            setState({ ...IDLE, phase: "streaming", text });
          }, PAINT_MS);
        }
      });
      if (result) {
        const limited = reachedLimit(result, body.max_tokens ?? undefined);
        finish("completed", limited ? { kind: "limit", maxTokens: body.max_tokens! } : null, result);
      } else {
        finish("failed", error ?? { kind: "cut" });
      }
    } catch {
      if (controller.signal.aborted) finish("stopped", { kind: "stopped" });
      else if (text) finish("failed", { kind: "cut" });
      else {
        finish("failed", {
          kind: "error",
          detail: "The server can’t be reached. Check your connection, then run it again.",
          retryable: false,
        });
      }
    }
  }

  return { state, start, stop: () => controllerRef.current?.abort() };
}
