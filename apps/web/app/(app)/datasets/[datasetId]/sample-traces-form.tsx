"use client";
// Online eval panel: preview a reproducible sample of stored RAG traces (dry run), then add it
// to the dataset as a new merged version. Two submit buttons share one form; `intent` says which.

import { startTransition, useActionState } from "react";

import { MAX_SAMPLE_SIZE } from "@/lib/online-eval.ts";

import type { SampleState } from "../actions.ts";
import { CandidateBadge } from "./candidate-badge.tsx";

interface SampleTracesFormProps {
  action: (previous: SampleState, formData: FormData) => Promise<SampleState>;
  collections: { id: string; name: string }[];
}

const INITIAL: SampleState = { error: null, message: null, result: null };

export function SampleTracesForm({ action, collections }: SampleTracesFormProps) {
  const [state, formAction, pending] = useActionState(action, INITIAL);
  const preview = state.result;

  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        // The clicked button (the "submitter") adds its name/value, i.e. intent=preview|create.
        const submitter = (event.nativeEvent as SubmitEvent).submitter;
        const formData = new FormData(event.currentTarget, submitter);
        startTransition(() => formAction(formData)); // keeps the inputs for the next try
      }}
    >
      <label>
        Collection
        <select name="collection_id" required defaultValue={collections[0]?.id}>
          {collections.map((collection) => (
            <option key={collection.id} value={collection.id}>
              {collection.name}
            </option>
          ))}
        </select>
      </label>
      <div className="columns">
        <label>
          Size (new cases)
          <input name="size" type="number" min={1} max={MAX_SAMPLE_SIZE} step={1} defaultValue={20} />
        </label>
        <label>
          Seed
          <input name="seed" type="number" step={1} defaultValue={0} />
        </label>
        <label>
          From (UTC day)
          <input name="since" type="date" />
        </label>
        <label>
          To (UTC day, inclusive)
          <input name="until" type="date" />
        </label>
        <label>
          Verifier
          <select name="grounded" defaultValue="">
            <option value="">Any answer</option>
            <option value="true">Grounded only</option>
            <option value="false">Rejected only (not grounded)</option>
          </select>
        </label>
        <label>
          Route
          <select name="route" defaultValue="">
            <option value="">Any route</option>
            <option value="kb">Knowledge base</option>
            <option value="direct">Direct (router skipped retrieval)</option>
          </select>
        </label>
      </div>
      <p className="muted small">
        Same seed and same traces give the same sample. Questions already in the dataset are skipped, and
        sampled cases are added as <code>production</code> cases to a new version (merge).
      </p>
      {state.error && (
        <p role="alert" className="form-error">
          {state.error}
        </p>
      )}
      {state.message && (
        <p role="status" className="form-success">
          {state.message}
        </p>
      )}
      <div className="button-row">
        <button type="submit" name="intent" value="preview" className="button button-outline" disabled={pending}>
          {pending ? "Sampling…" : "Preview sample"}
        </button>
        <button type="submit" name="intent" value="create" className="button" disabled={pending}>
          Create version
        </button>
      </div>
      {preview && preview.cases.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Production question</th>
              <th>Production answer</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {preview.cases.map((item, index) => (
              <tr key={preview.sampled_trace_ids[index] ?? index}>
                <td>{item.question}</td>
                <td>{item.expected_answer}</td>
                <td>
                  <CandidateBadge />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </form>
  );
}
