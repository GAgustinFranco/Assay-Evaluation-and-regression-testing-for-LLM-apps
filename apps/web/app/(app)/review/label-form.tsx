"use client";
// The label picker with keyboard shortcuts: 1/2/3 choose correct/partial/incorrect, Enter saves
// (and the page then shows the next item). It only receives the result's id, never its scores.

import { useActionState, useEffect, useRef, useState } from "react";

import { INITIAL_FORM_STATE, type FormState } from "@/lib/forms.ts";
import { LABELS, labelForKey, type HumanLabelValue } from "@/lib/review.ts";

interface LabelFormProps {
  current: HumanLabelValue | null;
  action: (previous: FormState, formData: FormData) => Promise<FormState>;
}

/** Typing in a field must not trigger shortcuts. */
function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))
  );
}

export function LabelForm({ current, action }: LabelFormProps) {
  const [state, formAction, pending] = useActionState(action, INITIAL_FORM_STATE);
  const [selected, setSelected] = useState<HumanLabelValue | null>(current);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) return;
      const label = labelForKey(event.key);
      if (label) {
        event.preventDefault();
        setSelected(label);
      } else if (event.key === "Enter" && formRef.current) {
        event.preventDefault();
        // requestSubmit() runs the form's action like a click on a submit button would.
        formRef.current.requestSubmit();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <form ref={formRef} action={formAction} className="inline-form pick-form">
      {LABELS.map((label, index) => (
        <label key={label} className={selected === label ? "button" : "button button-outline"}>
          <input
            type="radio"
            name="label"
            value={label}
            checked={selected === label}
            onChange={() => setSelected(label)}
            className="visually-hidden"
          />
          <kbd>{index + 1}</kbd> {label}
        </label>
      ))}
      <button type="submit" className="button" disabled={pending || selected === null}>
        Save and next <kbd>Enter</kbd>
      </button>
      {state.error && (
        <span role="alert" className="form-error small">
          {state.error}
        </span>
      )}
    </form>
  );
}
