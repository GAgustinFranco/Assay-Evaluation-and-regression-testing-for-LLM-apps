/** Stand-in for a table while it loads: same header, row count and row height as the table it is replaced by. */
export function TableSkeleton({ rows, kind }: { rows: number; kind: "list" | "version" | "case" }) {
  return (
    <div className="skeleton-table" aria-hidden="true">
      <div className="skeleton-head" />
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className={`skeleton-row skeleton-${kind}`}>
          <span className="skeleton" style={{ width: "38%" }} />
          <span className="skeleton" style={{ width: "24%" }} />
          <span className="skeleton" style={{ width: "10%" }} />
        </div>
      ))}
    </div>
  );
}
