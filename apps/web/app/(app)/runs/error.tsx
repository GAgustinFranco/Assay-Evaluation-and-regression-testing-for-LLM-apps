"use client";
// error.tsx is Next.js's error boundary for this route segment (runs list and run page). It must be a
// client component; `reset` re-renders the segment, which re-fetches the data on the server.

export default function RunsError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div className="callout callout-error error-state" role="alert">
      <p className="empty-state-title">Runs could not be loaded</p>
      <p className="empty-state-text">
        The API did not answer. Check that it is running, then try again.
        {error.digest && (
          <>
            {" "}
            Reference <span className="mono">{error.digest}</span>.
          </>
        )}
      </p>
      <button type="button" className="button button-outline" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
