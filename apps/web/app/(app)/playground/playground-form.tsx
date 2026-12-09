"use client";
// Client component: fetches the SSE relay and appends each token to the output as it arrives.

import { useRef, useState, type FormEvent } from "react";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import {
  PROVIDERS,
  buildPlaygroundRequest,
  formatCost,
  formatMs,
  readEventStream,
  templateVariables,
  type PlaygroundResult,
} from "@/lib/playground.ts";

export interface SavedPrompt {
  id: string;
  name: string;
  version: number;
  template: string;
  variables: string[];
}

interface PlaygroundFormProps {
  projectId: string;
  prompts: SavedPrompt[];
}

export function PlaygroundForm({ projectId, prompts }: PlaygroundFormProps) {
  const [promptId, setPromptId] = useState("");
  const [template, setTemplate] = useState("Explain {{ topic }} in two sentences.");
  const [values, setValues] = useState<Record<string, string>>({ topic: "server-sent events" });
  const [system, setSystem] = useState("");
  const [provider, setProvider] = useState("");
  const [model, setModel] = useState("");
  const [temperature, setTemperature] = useState("0");
  const [maxTokens, setMaxTokens] = useState("");

  const [output, setOutput] = useState("");
  const [result, setResult] = useState<PlaygroundResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const saved = prompts.find((prompt) => prompt.id === promptId);
  const variables = saved ? saved.variables : templateVariables(template);

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const controller = new AbortController();
    abortRef.current = controller;
    setOutput("");
    setResult(null);
    setError(null);
    setRunning(true);
    const body = buildPlaygroundRequest({
      promptId,
      template,
      // Only the variables the selected template declares: the API rejects unexpected ones.
      variables: Object.fromEntries(variables.map((name) => [name, values[name] ?? ""])),
      system,
      provider,
      model,
      temperature,
      maxTokens,
    });
    try {
      const response = await fetch(`/playground/stream?project=${encodeURIComponent(projectId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      const contentType = response.headers.get("content-type") ?? "";
      if (!response.ok || !contentType.startsWith("text/event-stream") || !response.body) {
        const payload: unknown = contentType.includes("json") ? await response.json() : null;
        setError(
          payload ? apiErrorMessage(response.status, payload) : "Session expired: reload the page.",
        );
        return;
      }
      await readEventStream(response.body, (streamEvent) => {
        if (streamEvent.type === "token") setOutput((text) => text + streamEvent.text);
        else if (streamEvent.type === "done") setResult(streamEvent.result);
        else setError(streamEvent.detail);
      });
    } catch (caught) {
      if (!controller.signal.aborted) setError(`Stream failed: ${String(caught)}`);
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  }

  return (
    <div className="columns">
      <form className="form card" onSubmit={run}>
        <label>
          Prompt
          <select value={promptId} onChange={(event) => setPromptId(event.target.value)}>
            <option value="">Ad-hoc template</option>
            {prompts.map((prompt) => (
              <option key={prompt.id} value={prompt.id}>
                {prompt.name} (v{prompt.version})
              </option>
            ))}
          </select>
        </label>
        <label>
          Template <span className="muted small">(use {"{{variable}}"} placeholders)</span>
          <textarea
            className="mono"
            rows={6}
            required
            readOnly={Boolean(saved)}
            value={saved ? saved.template : template}
            onChange={(event) => setTemplate(event.target.value)}
          />
        </label>
        {variables.map((name) => (
          <label key={name}>
            <span className="mono">{name}</span>
            <textarea
              rows={2}
              value={values[name] ?? ""}
              onChange={(event) => setValues((current) => ({ ...current, [name]: event.target.value }))}
            />
          </label>
        ))}
        <label>
          System <span className="muted small">(optional)</span>
          <textarea rows={2} value={system} onChange={(event) => setSystem(event.target.value)} />
        </label>
        <div className="inline-form">
          <label>
            Provider{" "}
            <select value={provider} onChange={(event) => setProvider(event.target.value)}>
              <option value="">Default (LLM_PROVIDER)</option>
              {PROVIDERS.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Model{" "}
            <input value={model} placeholder="default" onChange={(event) => setModel(event.target.value)} />
          </label>
          <label>
            Temperature{" "}
            <input
              type="number"
              min={0}
              max={2}
              step={0.1}
              value={temperature}
              onChange={(event) => setTemperature(event.target.value)}
            />
          </label>
          <label>
            Max tokens{" "}
            <input
              type="number"
              min={1}
              max={8192}
              value={maxTokens}
              placeholder="model default"
              onChange={(event) => setMaxTokens(event.target.value)}
            />
          </label>
        </div>
        <div className="inline-form">
          <button type="submit" className="button" disabled={running}>
            {running ? "Streaming…" : "Run"}
          </button>
          {running && (
            <button type="button" className="link-button" onClick={() => abortRef.current?.abort()}>
              Stop
            </button>
          )}
        </div>
      </form>

      <section className="card" aria-live="polite">
        <h2>Output</h2>
        <pre className="code-block playground-output">{output || (running ? "…" : "Run a prompt to see tokens here.")}</pre>
        {error && (
          <p role="alert" className="form-error">
            {error}
          </p>
        )}
        {result && (
          <table className="table">
            <tbody>
              <tr>
                <th>Model</th>
                <td>
                  {result.provider} / {result.model}
                </td>
              </tr>
              <tr>
                <th>Tokens</th>
                <td>
                  {result.input_tokens} in · {result.output_tokens} out
                </td>
              </tr>
              <tr>
                <th>Estimated cost</th>
                <td>{formatCost(result.cost_usd)}</td>
              </tr>
              <tr>
                <th>Time to first token</th>
                <td>{formatMs(result.ttft_ms)}</td>
              </tr>
              <tr>
                <th>Total time</th>
                <td>{formatMs(result.total_ms)}</td>
              </tr>
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
