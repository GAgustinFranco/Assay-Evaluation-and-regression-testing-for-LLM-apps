// Turns FastAPI error bodies into short messages for forms.

export interface RowError {
  row: number | null; // 1-based CSV record (header = 1); null for file-level errors
  field: string | null;
  message: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * FastAPI sends `{"detail": ...}` where detail is a string (HTTPException), an object with a
 * `message` (our structured errors) or a list of Pydantic validation errors (422).
 */
export function apiErrorMessage(status: number, body: unknown): string {
  const detail = isRecord(body) ? body.detail : undefined;
  if (typeof detail === "string") return detail;
  if (isRecord(detail) && typeof detail.message === "string") return detail.message;
  if (Array.isArray(detail)) {
    const parts = detail.filter(isRecord).map((item) => {
      const loc = Array.isArray(item.loc) ? item.loc.filter((part) => part !== "body") : [];
      const where = loc.length > 0 ? `${loc.join(".")}: ` : "";
      return `${where}${String(item.msg ?? "invalid value")}`;
    });
    if (parts.length > 0) return parts.join("; ");
  }
  return `Request failed (HTTP ${status}).`;
}

/** Row-level CSV errors from the import endpoint's 422 body, or [] if it has none. */
export function csvRowErrors(body: unknown): RowError[] {
  const detail = isRecord(body) ? body.detail : undefined;
  if (!isRecord(detail) || !Array.isArray(detail.errors)) return [];
  return detail.errors.filter(isRecord).map((error) => ({
    row: typeof error.row === "number" ? error.row : null,
    field: typeof error.field === "string" ? error.field : null,
    message: String(error.message ?? "Invalid row"),
  }));
}
