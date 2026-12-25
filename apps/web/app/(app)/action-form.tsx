"use client";
// One form component for every server action that returns a FormState: shows pending, errors
// (including CSV row errors) and success messages.

import { startTransition, useActionState, useEffect, useRef, type ReactNode } from "react";

import { INITIAL_FORM_STATE, type FormState } from "@/lib/forms.ts";

interface ActionFormProps {
  action: (previous: FormState, formData: FormData) => Promise<FormState>;
  submitLabel: string;
  /** Ask before submitting, for actions that can't be undone. */
  confirmText?: string;
  /** Clear the inputs after a successful submit (create forms); edit forms keep their values. */
  resetOnSuccess?: boolean;
  children: ReactNode;
}

export function ActionForm({ action, submitLabel, confirmText, resetOnSuccess = false, children }: ActionFormProps) {
  const [state, formAction, pending] = useActionState(action, INITIAL_FORM_STATE);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (resetOnSuccess && state.message) formRef.current?.reset();
  }, [state, resetOnSuccess]);

  return (
    <form
      ref={formRef}
      className="form"
      // React resets a <form action={...}> after every submit, which would wipe a long template
      // when the API rejects it; submitting by hand keeps the inputs until we decide to reset.
      onSubmit={(event) => {
        event.preventDefault();
        if (confirmText && !window.confirm(confirmText)) return;
        const formData = new FormData(event.currentTarget);
        startTransition(() => formAction(formData));
      }}
    >
      {children}
      {/* Above the messages, so a late error never moves the button from under the pointer. */}
      <div>
        <button type="submit" className="button" disabled={pending}>
          {/* Both labels share one grid cell: the button keeps the width of the longer one. */}
          <span className="button-labels">
            <span data-hidden={pending || undefined}>{submitLabel}</span>
            <span data-hidden={!pending || undefined}>Saving…</span>
          </span>
        </button>
      </div>
      {state.error && (
        <p role="alert" className="form-error">
          {state.error}
        </p>
      )}
      {state.rowErrors.length > 0 && (
        <table className="table row-errors">
          <thead>
            <tr>
              <th>Row</th>
              <th>Field</th>
              <th>Problem</th>
            </tr>
          </thead>
          <tbody>
            {state.rowErrors.map((error, index) => (
              <tr key={index}>
                <td>{error.row ?? "file"}</td>
                <td>{error.field ?? "—"}</td>
                <td>{error.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {state.message && (
        <p role="status" className="form-success">
          {state.message}
        </p>
      )}
    </form>
  );
}
