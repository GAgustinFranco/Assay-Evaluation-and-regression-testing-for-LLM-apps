"use client";
// CSV import. The file is read and checked here first, so its problems show before anything is sent.
import { startTransition, useActionState, useMemo, useRef, useState, type DragEvent } from "react";

import { checkCsv, decodeCsv, SAMPLE_CSV } from "@/lib/csv.ts";
import { formatCount } from "@/lib/format.ts";
import { INITIAL_FORM_STATE, type FormState } from "@/lib/forms.ts";
import { plural } from "@/lib/online-eval.ts";

import { Field, FieldErrorsProvider, useFieldErrors } from "../../field.tsx";
import { RowProblems } from "./row-problems.tsx";

interface ImportFormProps {
  action: (previous: FormState, formData: FormData) => Promise<FormState>;
  latestVersion: number;
  latestCases: number;
}

/** What will be imported. A chosen file has a name; pasted rows do not. */
interface Source {
  name: string | null;
  text: string;
}

const NOTHING: Source = { name: null, text: "" };

export function ImportForm({ action, latestVersion, latestCases }: ImportFormProps) {
  const { errors, showErrors, formRef, formProps } = useFieldErrors();
  const [source, setSource] = useState<Source>(NOTHING);
  const [fileError, setFileError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const problemsRef = useRef<HTMLDivElement>(null);
  const [state, formAction, pending] = useActionState(async (previous: FormState, formData: FormData) => {
    const next = await action(previous, formData);
    if (next.message) {
      setSource(NOTHING);
      formRef.current?.reset();
    }
    return next;
  }, INITIAL_FORM_STATE);
  // The last answer is about the last CSV sent: choosing another one makes it old news.
  const [edited, setEdited] = useState(false);

  const change = (next: Source) => {
    setSource(next);
    setFileError(null);
    setEdited(true);
  };

  const readFile = async (file: File | undefined) => {
    if (!file) return;
    const decoded = decodeCsv(new Uint8Array(await file.arrayBuffer()));
    if (decoded.ok) return change({ name: file.name, text: decoded.text });
    change(NOTHING);
    setFileError(`${file.name}: ${decoded.error}`);
  };

  // Up to 5 MB of text: checked once per change, not on every render.
  const check = useMemo(() => (source.text.trim() === "" ? null : checkCsv(source.text)), [source.text]);
  const answered = !edited && !pending;
  const problems = check?.problems.length ? check.problems : answered ? state.rowErrors : [];

  return (
    <form
      ref={formRef}
      className="form"
      {...formProps}
      onSubmit={(event) => {
        event.preventDefault();
        if (check === null) {
          setFileError((current) => current ?? "Choose a CSV file or paste its rows.");
          fileRef.current?.focus();
          return;
        }
        if (check.problems.length > 0) return problemsRef.current?.focus();
        const formData = new FormData(event.currentTarget);
        formData.delete("pasted"); // the same rows go in the file below
        formData.set("csv", new File([source.text], source.name ?? "pasted.csv", { type: "text/csv" }));
        showErrors();
        setEdited(false);
        startTransition(() => formAction(formData));
      }}
    >
      <FieldErrorsProvider value={errors}>
        <div className="field">
          <div
            className="drop-zone"
            data-dragging={dragging || undefined}
            data-invalid={fileError !== null || undefined}
            onDragOver={(event: DragEvent) => {
              event.preventDefault(); // without this the browser opens the file instead
              setDragging(true);
            }}
            onDragLeave={(event: DragEvent) => {
              // Also fires when the pointer moves onto the button inside, which is not leaving.
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
            }}
            onDrop={(event: DragEvent) => {
              event.preventDefault();
              setDragging(false);
              void readFile(event.dataTransfer.files[0]);
            }}
          >
            <input
              ref={fileRef}
              id="csv-file"
              type="file"
              accept=".csv,text/csv"
              className="visually-hidden"
              aria-describedby={fileError ? "csv-hint csv-error" : "csv-hint"}
              aria-invalid={fileError !== null || undefined}
              onChange={(event) => {
                void readFile(event.target.files?.[0]);
                event.target.value = ""; // so choosing the same file again, once fixed, counts as a change
              }}
            />
            <label htmlFor="csv-file" className="button button-outline">
              {source.name ? "Choose another file" : "Choose CSV file"}
            </label>
            {source.name ? (
              <span className="drop-zone-file">
                <span className="truncate" title={source.name}>
                  {source.name}
                </span>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    change(NOTHING);
                    fileRef.current?.focus(); // this button goes away with the file
                  }}
                >
                  Remove
                </button>
              </span>
            ) : (
              <span className="muted drop-zone-tip">or drop it here</span>
            )}
          </div>
          <p id="csv-hint" className="field-hint">
            The first row names the columns: <code>question</code>, <code>expected_answer</code>, <code>category</code>{" "}
            and, if you want, <code>key</code>. Up to 5&nbsp;MB.{" "}
            <a href={`data:text/csv;charset=utf-8,${encodeURIComponent(SAMPLE_CSV)}`} download="assay-sample.csv">
              Download a sample
            </a>
          </p>
          {fileError && (
            <p id="csv-error" role="alert" className="form-error">
              {fileError}
            </p>
          )}
        </div>

        {source.name === null && (
          <Field
            as="textarea"
            label="Or paste the rows"
            name="pasted"
            noun="CSV"
            rows={4}
            className="mono"
            spellCheck={false}
            placeholder={SAMPLE_CSV.split("\n").slice(0, 2).join("\n")}
            value={source.text}
            onChange={(event) => change({ name: null, text: event.target.value })}
          />
        )}

        <div ref={problemsRef} tabIndex={-1} className="csv-check" role="status">
          {check && check.problems.length === 0 && problems.length === 0 && (
            <p>
              {plural(check.cases, "case")} in {check.categories === 1 ? "1 category" : `${formatCount(check.categories)} categories`},
              ready to import.
            </p>
          )}
          {problems.length > 0 && (
            <p className="form-error">
              {plural(problems.length, "problem")} to fix{check?.cases ? ` in ${plural(check.cases, "case")}` : ""}.
              Nothing is imported until every row is right.
            </p>
          )}
        </div>
        {problems.length > 0 && <RowProblems problems={problems} />}

        {latestCases === 0 ? (
          <input type="hidden" name="mode" value="replace" />
        ) : (
          <fieldset className="choices">
            <legend>What to do with the {plural(latestCases, "case")} in v{latestVersion}</legend>
            <label>
              <input type="radio" name="mode" value="replace" defaultChecked />
              <span>
                Replace them
                <span className="field-hint">The new version has only the cases of this CSV.</span>
              </span>
            </label>
            <label>
              <input type="radio" name="mode" value="merge" />
              <span>
                Keep them and add these
                <span className="field-hint">A case with the same key, or the same question, is updated.</span>
              </span>
            </label>
          </fieldset>
        )}
        <Field
          id="import-note"
          label="Note (optional)"
          name="note"
          noun="note"
          maxLength={500}
          placeholder="Where these cases come from…"
          autoComplete="off"
        />
      </FieldErrorsProvider>
      <div>
        <button type="submit" className="button" disabled={pending}>
          <span className="button-labels">
            <span data-hidden={pending || undefined}>Import as v{latestVersion + 1}</span>
            <span data-hidden={!pending || undefined}>Importing…</span>
          </span>
        </button>
      </div>
      {answered && state.error && state.rowErrors.length === 0 && (
        <p role="alert" className="form-error">
          {state.error}
        </p>
      )}
      {answered && state.message && (
        <p role="status" className="form-success">
          {state.message} <a href="#cases">See the cases</a>
        </p>
      )}
    </form>
  );
}
