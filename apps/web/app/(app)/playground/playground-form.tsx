"use client";
// The settings of a playground run. The other half of the page, with the Run button, is OutputPanel.
import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";

import { PROVIDERS, buildPlaygroundRequest } from "@/lib/playground.ts";
import { checkTemplate } from "@/lib/prompts.ts";

import { Field, FieldErrorsProvider, useFieldErrors } from "../field.tsx";
import { VariableHint } from "./copy.tsx";
import { OutputPanel } from "./output-panel.tsx";
import { useStream } from "./use-stream.ts";

export interface SavedPrompt {
  id: string;
  name: string;
  version: number;
  template: string;
  variables: string[];
}

const FORM_ID = "playground-form";

const PROVIDER_NAMES: Record<(typeof PROVIDERS)[number], string> = {
  fake: "Fake (offline test)",
  ollama: "Ollama (local)",
  gemini: "Gemini",
  groq: "Groq",
};

const PROVIDER_OPTIONS = [
  { value: "", label: "Server default" },
  ...PROVIDERS.map((name) => ({ value: name, label: PROVIDER_NAMES[name] })),
];

export function PlaygroundForm({ projectId, prompts }: { projectId: string; prompts: SavedPrompt[] }) {
  const [promptId, setPromptId] = useState("");
  const [template, setTemplate] = useState("Explain {{topic}} in two sentences.");
  const [values, setValues] = useState<Record<string, string>>({ topic: "server-sent events" });
  const { errors, formRef, formProps, showErrors } = useFieldErrors();
  const { state, start, stop } = useStream(projectId);
  const panelRef = useRef<HTMLElement>(null);
  const templateRef = useRef<HTMLTextAreaElement>(null);

  const saved = prompts.find((prompt) => prompt.id === promptId);
  const variables = saved ? saved.variables : checkTemplate(template).variables;

  function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const settings = new FormData(event.currentTarget);
    const text = (name: string) => String(settings.get(name) ?? "");
    void start(
      buildPlaygroundRequest({
        promptId,
        template,
        // Only the variables the selected template declares: the API rejects unexpected ones.
        variables: Object.fromEntries(variables.map((name) => [name, values[name] ?? ""])),
        system: text("system"),
        provider: text("provider"),
        model: text("model"),
        temperature: text("temperature"),
        maxTokens: text("max-tokens"),
      }),
    );
    // In one column the output is below the settings, maybe out of sight. No animation for the keyboard.
    const panel = panelRef.current?.getBoundingClientRect();
    if (panel && panel.top >= event.currentTarget.getBoundingClientRect().bottom) {
      const pressed = (event.nativeEvent as SubmitEvent).submitter !== null;
      const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      panelRef.current?.scrollIntoView({ block: "start", behavior: pressed && !still ? "smooth" : "auto" });
    }
  }

  function choosePrompt(id: string) {
    setPromptId(id);
    showErrors({});
  }

  return (
    <div className="playground">
      <FieldErrorsProvider value={errors}>
        <form
          id={FORM_ID}
          ref={formRef}
          className="form card playground-form"
          aria-label="Prompt and settings"
          onSubmit={run}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return;
            event.preventDefault();
            event.currentTarget.requestSubmit();
          }}
          {...formProps}
        >
          <Field
            as="select"
            label="Prompt"
            name="prompt"
            noun="prompt"
            value={promptId}
            onChange={(event) => choosePrompt(event.target.value)}
            options={[
              { value: "", label: "Write one here" },
              ...prompts.map((prompt) => ({ value: prompt.id, label: `${prompt.name} (v${prompt.version})` })),
            ]}
          />
          <Field
            as="textarea"
            label="Template"
            name="template"
            noun="template"
            className="mono"
            rows={6}
            required
            maxLength={50_000}
            spellCheck={false}
            dir="auto"
            readOnly={Boolean(saved)}
            value={saved ? saved.template : template}
            ref={(textarea: HTMLTextAreaElement | null) => {
              templateRef.current = textarea;
              textarea?.setCustomValidity(checkTemplate(textarea.value).problem ?? "");
            }}
            onChange={(event) => {
              event.target.setCustomValidity(checkTemplate(event.target.value).problem ?? "");
              setTemplate(event.target.value);
            }}
          >
            {saved ? (
              <p className="field-note">
                Saved versions can’t be changed.{" "}
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    setTemplate(saved.template);
                    choosePrompt("");
                    templateRef.current?.focus();
                  }}
                >
                  Edit a copy here
                </button>{" "}
                or <Link href={`/prompts/${saved.id}`}>open the prompt</Link>.
              </p>
            ) : (
              <VariableHint />
            )}
          </Field>
          {variables.map((name) => (
            <Field
              key={name}
              as="textarea"
              label={<span className="mono playground-variable">{name}</span>}
              name={`variable-${name}`}
              noun="value"
              rows={2}
              dir="auto"
              value={values[name] ?? ""}
              onChange={(event) => setValues((current) => ({ ...current, [name]: event.target.value }))}
            />
          ))}
          <Field
            as="textarea"
            label="System prompt (optional)"
            name="system"
            noun="system prompt"
            rows={2}
            maxLength={10_000}
            dir="auto"
          />
          <div className="playground-settings">
            <Field as="select" label="Provider" name="provider" noun="provider" options={PROVIDER_OPTIONS} />
            <Field
              label="Model"
              name="model"
              noun="model"
              placeholder="Provider’s default"
              maxLength={200}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
            <Field
              label="Temperature"
              name="temperature"
              noun="temperature"
              type="number"
              inputMode="decimal"
              min={0}
              max={2}
              step="any"
              required
              defaultValue="0"
              autoComplete="off"
            />
            <Field
              label="Max tokens"
              name="max-tokens"
              noun="limit"
              type="number"
              inputMode="numeric"
              min={1}
              max={8192}
              placeholder="Model’s limit"
              autoComplete="off"
            />
          </div>
        </form>
      </FieldErrorsProvider>
      <OutputPanel state={state} formId={FORM_ID} panelRef={panelRef} onStop={stop} />
    </div>
  );
}
