"use client";
// One form component for every server action that returns a FormState: shows pending, errors and success messages.
// Inputs written as <Field> get their errors next to them.

import { startTransition, useActionState, useEffect, type ReactNode } from "react";

import { INITIAL_FORM_STATE, type FormState } from "@/lib/forms.ts";

import { FieldErrorsProvider, useFieldErrors } from "./field.tsx";

interface ActionFormProps {
  action: (previous: FormState, formData: FormData) => Promise<FormState>;
  submitLabel: string;
  /** The button while the action runs, e.g. "Creating…". */
  pendingLabel?: string;
  /** Ask before submitting, for actions that can't be undone. */
  confirmText?: string;
  /** Clear the inputs after a successful submit (create forms); edit forms keep their values. */
  resetOnSuccess?: boolean;
  children: ReactNode;
}

export function ActionForm({
  action,
  submitLabel,
  pendingLabel = "Saving…",
  confirmText,
  resetOnSuccess = false,
  children,
}: ActionFormProps) {
  const { errors, showErrors, formRef, formProps } = useFieldErrors();
  const [state, formAction, pending] = useActionState(async (previous: FormState, formData: FormData) => {
    const next = (await action(previous, formData)) ?? previous; // an action that redirects may return nothing
    showErrors(next.fieldErrors);
    return next;
  }, INITIAL_FORM_STATE);

  useEffect(() => {
    if (resetOnSuccess && state.message) formRef.current?.reset();
  }, [state, resetOnSuccess, formRef]);

  return (
    <form
      ref={formRef}
      className="form"
      {...formProps}
      // React resets a <form action={...}> after every submit, which would wipe a long template
      // when the API rejects it; submitting by hand keeps the inputs until we decide to reset.
      onSubmit={(event) => {
        event.preventDefault();
        if (confirmText && !window.confirm(confirmText)) return;
        const formData = new FormData(event.currentTarget);
        startTransition(() => formAction(formData));
      }}
    >
      <FieldErrorsProvider value={errors}>{children}</FieldErrorsProvider>
      {/* Above the messages, so a late error never moves the button from under the pointer. */}
      <div>
        <button type="submit" className="button" disabled={pending}>
          {/* Both labels share one grid cell: the button keeps the width of the longer one. */}
          <span className="button-labels">
            <span data-hidden={pending || undefined}>{submitLabel}</span>
            <span data-hidden={!pending || undefined}>{pendingLabel}</span>
          </span>
        </button>
      </div>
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
    </form>
  );
}
