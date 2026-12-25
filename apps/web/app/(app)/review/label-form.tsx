"use client";
// The label picker: 1/2/3 choose, Enter saves, P and S move without saving. It only receives links and the
// user's own label, never a score. It stays at the bottom of the screen while a long output scrolls.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { startTransition, useActionState, useEffect, useEffectEvent, useState, type ReactNode } from "react";

import { INITIAL_FORM_STATE } from "@/lib/forms.ts";
import { LABELS, LABEL_TEXT, shortcutFor, type HumanLabelValue } from "@/lib/review.ts";

import { guarded, type FormAction } from "../guarded.ts";
import { LinkPending } from "../runs/pending.tsx";
import { useShortcuts } from "./shortcuts.ts";

interface LabelFormProps {
  current: HumanLabelValue | null;
  previousHref: string | null;
  skipHref: string | null;
  action: FormAction;
}

/** Elements that use Enter or letters themselves. The label radios do not, so shortcuts work on them. */
function hasOwnKeys(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  if (target instanceof HTMLInputElement) return target.type !== "radio" && target.type !== "checkbox";
  return /^(TEXTAREA|SELECT)$/.test(target.tagName);
}

const usesEnter = (target: EventTarget | null) =>
  target instanceof HTMLElement && target.closest("a, button, summary") !== null;

export function LabelForm({ current, previousHref, skipHref, action }: LabelFormProps) {
  const [state, submit, saving] = useActionState(guarded(action), INITIAL_FORM_STATE);
  const [selected, setSelected] = useState<HumanLabelValue | null>(current);
  const [missing, setMissing] = useState(false);
  const [shortcuts, setShortcuts] = useShortcuts();
  const router = useRouter();

  function choose(label: HumanLabelValue) {
    if (saving) return;
    setSelected(label);
    setMissing(false);
  }

  function save() {
    if (saving) return;
    if (!selected) {
      setMissing(true);
      return;
    }
    const formData = new FormData();
    formData.set("label", selected);
    startTransition(() => submit(formData));
  }

  // An effect event always sees the latest state without adding and removing the listener on every render.
  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (!shortcuts || event.defaultPrevented || event.repeat) return;
    if (event.ctrlKey || event.metaKey || event.altKey || hasOwnKeys(event.target)) return;
    const shortcut = shortcutFor(event.key);
    if (!shortcut || (shortcut === "save" && usesEnter(event.target))) return;
    event.preventDefault();
    if (shortcut === "save") save();
    else if (shortcut === "previous" || shortcut === "skip") {
      const href = shortcut === "previous" ? previousHref : skipHref;
      if (href && !saving) router.push(href, { scroll: false });
    } else choose(shortcut);
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => onKeyDown(event);
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);

  const error = state.error ?? (missing ? "Choose a label first." : null);
  const key = (name: string) => (
    <kbd aria-hidden="true" data-off={!shortcuts || undefined}>
      {name}
    </kbd>
  );

  return (
    <form
      className="label-bar"
      aria-busy={saving}
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <fieldset className="label-choices">
        <legend className="visually-hidden">Your label</legend>
        {LABELS.map((label, index) => (
          <label key={label} className="button button-outline">
            <input
              type="radio"
              name="label"
              value={label}
              checked={selected === label}
              onChange={() => choose(label)}
              aria-keyshortcuts={shortcuts ? String(index + 1) : undefined}
              className="visually-hidden"
            />
            {LABEL_TEXT[label]} {key(String(index + 1))}
          </label>
        ))}
      </fieldset>
      <div className="label-moves">
        <Move href={previousHref} label="Previous" shortcut={shortcuts ? "P" : undefined}>
          {key("P")}
        </Move>
        <button type="submit" className="button" aria-keyshortcuts={shortcuts ? "Enter" : undefined}>
          <span className="button-labels">
            <span data-hidden={saving || undefined}>Save and next</span>
            <span data-hidden={!saving || undefined}>Saving…</span>
          </span>
          {key("Enter")}
        </button>
        <Move href={skipHref} label="Skip" shortcut={shortcuts ? "S" : undefined}>
          {key("S")}
        </Move>
      </div>
      <label className="check-label small shortcut-switch">
        <input type="checkbox" checked={shortcuts} onChange={(event) => setShortcuts(event.target.checked)} />
        Keyboard shortcuts
      </label>
      {error && (
        <p role="alert" className="form-error label-error">
          {error}
        </p>
      )}
    </form>
  );
}

/** A link to another output, or its disabled twin in the same place. */
function Move({
  href,
  label,
  shortcut,
  children,
}: {
  href: string | null;
  label: string;
  shortcut: string | undefined;
  children: ReactNode;
}) {
  if (!href) {
    return (
      <span className="button button-outline" aria-disabled="true">
        {label} {children}
      </span>
    );
  }
  return (
    <Link href={href} scroll={false} className="button button-outline" aria-keyshortcuts={shortcut}>
      {label} {children}
      <LinkPending />
    </Link>
  );
}
