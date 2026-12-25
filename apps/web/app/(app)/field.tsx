"use client";
// A labelled form control with its hint and its error. The errors come from the form around it (useFieldErrors).

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type FormEvent,
  type ReactNode,
} from "react";

import { fieldProblem, type FieldErrors } from "@/lib/forms.ts";

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const FieldErrorsContext = createContext<FieldErrors>({});
export const FieldErrorsProvider = FieldErrorsContext.Provider;

function problemOf(control: Control): string {
  if (control.validity.customError) return control.validationMessage;
  const limits = control instanceof HTMLInputElement ? { min: control.min, max: control.max, type: control.type } : {};
  return fieldProblem(control.dataset.noun ?? "value", control.validity, limits);
}

/**
 * Errors of a form's fields. The browser still decides what is valid (required, min, max…), but its message goes
 * next to the field. An error shows on submit and then follows the typing, so it leaves as soon as it is fixed.
 * Controls without a `Field` around them keep the browser's own bubbles.
 */
export function useFieldErrors() {
  const [errors, setErrors] = useState<FieldErrors>({});
  const formRef = useRef<HTMLFormElement>(null);
  const focusPending = useRef(false);

  // After an answer from the server, take the user to the first field to fix.
  useEffect(() => {
    if (!focusPending.current) return;
    focusPending.current = false;
    formRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [errors]);

  return {
    errors,
    formRef,
    showErrors(next: FieldErrors = {}) {
      focusPending.current = Object.keys(next).length > 0;
      setErrors(next);
    },
    formProps: {
      onInvalidCapture(event: FormEvent<HTMLFormElement>) {
        const control = event.target as Control;
        if (!control.dataset.noun) return;
        event.preventDefault(); // no browser bubble, and no automatic focus either
        if (event.currentTarget.querySelector(":is(input, select, textarea):invalid") === control) control.focus();
        const message = problemOf(control);
        setErrors((current) => ({ ...current, [control.name]: message }));
      },
      onInput(event: FormEvent<HTMLFormElement>) {
        const control = event.target as Control;
        if (!(control.name in errors)) return;
        const rest = Object.fromEntries(Object.entries(errors).filter(([name]) => name !== control.name));
        setErrors(control.validity.valid ? rest : { ...rest, [control.name]: problemOf(control) });
      },
    },
  };
}

type FieldProps = {
  label: ReactNode;
  name: string;
  /** What the field asks for, as used in its errors: "name" gives "Enter a name." */
  noun: string;
  hint?: ReactNode;
  /** Shown between the control and the error, e.g. what was found in the text. */
  children?: ReactNode;
} & (
  | ({ as?: "input" } & ComponentProps<"input">)
  | ({ as: "textarea" } & ComponentProps<"textarea">)
  | ({ as: "select"; options: { value: string; label: string }[] } & ComponentProps<"select">)
);

export function Field({ label, noun, hint, children, ...control }: FieldProps) {
  const error = useContext(FieldErrorsContext)[control.name];
  // A page with two forms that ask for the same thing passes its own id to one of them.
  const id = control.id ?? `field-${control.name}`;
  const shared = {
    id,
    "data-noun": noun,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined,
  };
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint && (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      )}
      {renderControl(control, shared)}
      {children}
      {error && (
        <p id={`${id}-error`} className="form-error">
          {error}
        </p>
      )}
    </div>
  );
}

type ControlProps = Omit<FieldProps, "label" | "noun" | "hint" | "children">;

function renderControl({ as, ...props }: ControlProps, shared: object) {
  // "off" unless the field says otherwise: a browser's old values are noise in a prompt or a dataset.
  if (as === "textarea") return <textarea autoComplete="off" {...(props as ComponentProps<"textarea">)} {...shared} />;
  if (as === "select") {
    const { options, ...select } = props as ComponentProps<"select"> & { options: { value: string; label: string }[] };
    return (
      <select {...select} {...shared}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    );
  }
  return <input autoComplete="off" {...(props as ComponentProps<"input">)} {...shared} />;
}
