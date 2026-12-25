"use client";
// Online eval panel: preview a reproducible sample of stored RAG traces (dry run), then add it
// to the dataset as a new merged version. Two submit buttons share one form; `intent` says which.

import { startTransition, useActionState, useState } from "react";

import { MAX_SAMPLE_SIZE } from "@/lib/online-eval.ts";

import { Field, FieldErrorsProvider, useFieldErrors } from "../../field.tsx";
import { LongText } from "../../long-text.tsx";
import type { SampleState } from "../actions.ts";

interface SampleTracesFormProps {
  action: (previous: SampleState, formData: FormData) => Promise<SampleState>;
  collections: { id: string; name: string }[];
}

const INITIAL: SampleState = { error: null, message: null, result: null };

export function SampleTracesForm({ action, collections }: SampleTracesFormProps) {
  const { errors, showErrors, formRef, formProps } = useFieldErrors();
  const [state, formAction, pending] = useActionState(async (previous: SampleState, formData: FormData) => {
    const next = await action(previous, formData);
    showErrors(next.fieldErrors);
    return next;
  }, INITIAL);
  const [intent, setIntent] = useState("preview");
  // A preview belongs to the filters it was made with.
  const [stale, setStale] = useState(false);
  const preview = state.result?.version ? null : state.result;

  return (
    <form
      ref={formRef}
      className="form"
      {...formProps}
      onChange={() => setStale(true)}
      onSubmit={(event) => {
        event.preventDefault();
        // The clicked button (the "submitter") adds its name/value, i.e. intent=preview|create.
        const submitter = (event.nativeEvent as SubmitEvent).submitter;
        const formData = new FormData(event.currentTarget, submitter);
        setIntent(String(formData.get("intent")));
        setStale(false);
        startTransition(() => formAction(formData)); // keeps the inputs for the next try
      }}
    >
      <FieldErrorsProvider value={errors}>
        <div className="form-grid">
          <Field
            as="select"
            label="Collection"
            name="collection_id"
            noun="collection"
            required
            defaultValue={collections[0]?.id}
            options={collections.map(({ id, name }) => ({ value: id, label: name }))}
          />
          <Field
            label="Number of new cases"
            name="size"
            noun="number"
            type="number"
            inputMode="numeric"
            min={1}
            max={MAX_SAMPLE_SIZE}
            step={1}
            defaultValue={20}
            required
          />
          <Field label="From (UTC, optional)" name="since" noun="start date" type="date" />
          <Field label="To (UTC, included, optional)" name="until" noun="end date" type="date" />
          <Field
            as="select"
            label="Verifier result"
            name="grounded"
            noun="verifier result"
            defaultValue=""
            options={[
              { value: "", label: "Any" },
              { value: "true", label: "Grounded in the sources" },
              { value: "false", label: "Not grounded" },
            ]}
          />
          <Field
            as="select"
            label="Route"
            name="route"
            noun="route"
            defaultValue=""
            options={[
              { value: "", label: "Any" },
              { value: "kb", label: "Knowledge base" },
              { value: "direct", label: "Direct, without retrieval" },
            ]}
          />
          <Field
            label="Seed"
            hint="The same seed picks the same traces again."
            name="seed"
            noun="seed"
            type="number"
            step={1}
            defaultValue={0}
            required
          />
        </div>
      </FieldErrorsProvider>
      <div className="button-row">
        <SubmitButton value="preview" label="Preview sample" busy="Sampling…" pending={pending} intent={intent} />
        <SubmitButton value="create" label="Create version" busy="Creating…" pending={pending} intent={intent} />
      </div>
      {state.error && (
        <p role="alert" className="form-error">
          {state.error}
        </p>
      )}
      {state.message && (
        <p role="status" className={state.result?.version ? "form-success" : "small"}>
          {stale && preview ? "The filters changed. Preview again to see the new sample." : state.message}{" "}
          {state.result?.version && <a href="#cases">See the cases</a>}
        </p>
      )}
      {preview && preview.cases.length > 0 && (
        <table className="table preview-table" role="table" aria-label="Sample preview" data-stale={stale || undefined}>
          <thead role="rowgroup">
            <tr role="row">
              <th scope="col" role="columnheader">
                Production question
              </th>
              <th scope="col" role="columnheader">
                Production answer
              </th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {preview.cases.map((item, index) => (
              <tr key={preview.sampled_trace_ids[index] ?? index} role="row">
                <td role="cell">
                  <LongText text={item.question} label={`question ${index + 1}`} />
                </td>
                <td role="cell">
                  <span className="cell-label">Answer</span>
                  <LongText text={item.expected_answer} label={`answer ${index + 1}`} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </form>
  );
}

interface SubmitButtonProps {
  value: "preview" | "create";
  label: string;
  busy: string;
  pending: boolean;
  intent: string;
}

/** Only the button that was pressed says it is working. */
function SubmitButton({ value, label, busy, pending, intent }: SubmitButtonProps) {
  const working = pending && intent === value;
  return (
    <button
      type="submit"
      name="intent"
      value={value}
      className={value === "preview" ? "button button-outline" : "button"}
      disabled={pending}
    >
      <span className="button-labels">
        <span data-hidden={working || undefined}>{label}</span>
        <span data-hidden={!working || undefined}>{busy}</span>
      </span>
    </button>
  );
}
