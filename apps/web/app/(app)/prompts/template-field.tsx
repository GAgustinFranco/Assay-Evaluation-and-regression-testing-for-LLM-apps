"use client";
// The template editor: a textarea that says which variables it found, or what is wrong with a placeholder.
import { useCallback, useState } from "react";

import { checkTemplate } from "@/lib/prompts.ts";

import { Field } from "../field.tsx";

interface TemplateFieldProps {
  rows: number;
  /** The version being edited. Saving it unchanged would only add a copy, so the form asks for a change. */
  base?: { version: number; template: string };
}

export function TemplateField({ rows, base }: TemplateFieldProps) {
  const [variables, setVariables] = useState(() => checkTemplate(base?.template ?? "").variables);

  /** A custom validity makes the browser treat these problems like any other invalid input. */
  const validate = useCallback(
    (textarea: HTMLTextAreaElement) => {
      const check = checkTemplate(textarea.value);
      const unchanged = textarea.value === base?.template;
      const problem = unchanged ? `This is the same as v${base?.version}. Change the template to save a new version.` : check.problem;
      textarea.setCustomValidity(problem ?? "");
      return check;
    },
    [base?.template, base?.version],
  );

  return (
    <Field
      as="textarea"
      label="Template"
      hint={
        <>
          Mark the parts that change per case as variables, for example <code>{"{{question}}"}</code>.
        </>
      }
      name="template"
      noun="template"
      rows={rows}
      required
      maxLength={100_000}
      className="mono"
      spellCheck={false}
      dir="auto"
      defaultValue={base?.template}
      ref={(textarea: HTMLTextAreaElement | null) => {
        if (textarea) validate(textarea);
      }}
      onInput={(event) => setVariables(validate(event.currentTarget).variables)}
    >
      <p className="field-note">
        {variables.length > 0 ? (
          <>
            Variables: <span className="mono">{variables.join(", ")}</span>
          </>
        ) : (
          "No variables: the model would get the same text for every case."
        )}
      </p>
    </Field>
  );
}
