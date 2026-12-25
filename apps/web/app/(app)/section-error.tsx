"use client";
// What the error.tsx files of datasets and prompts render when the API does not answer.
export function SectionError({ what, digest, reset }: { what: string; digest?: string; reset: () => void }) {
  return (
    <div className="callout callout-error error-state" role="alert">
      <h1 className="empty-state-title">{what} could not be loaded</h1>
      <p className="empty-state-text">
        The API did not answer as expected. Check that it is running, then try again.
        {digest && (
          <>
            {" "}
            Reference <span className="mono">{digest}</span>.
          </>
        )}
      </p>
      <button type="button" className="button button-outline" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
