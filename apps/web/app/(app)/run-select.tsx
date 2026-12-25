// A labelled list of runs for the forms that start a comparison or a review.
export function RunSelect({
  label,
  name,
  value,
  options,
}: {
  label: string;
  name: string;
  value: string | null;
  options: { id: string; label: string }[];
}) {
  return (
    <label className="picker-field">
      {label}
      <select name={name} defaultValue={value ?? ""} required>
        <option value="">Choose a run</option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Same size as a form with `fields` of the above, a number field if it has one, and a button. */
export function PickerSkeleton({ fields, numberField }: { fields: string[]; numberField?: string }) {
  return (
    <div className="picker" aria-hidden="true">
      {fields.map((field) => (
        <span key={field} className="picker-field">
          {field}
          <span className="skeleton picker-skeleton" />
        </span>
      ))}
      {numberField && (
        <span className="picker-field picker-number">
          {numberField}
          <span className="skeleton picker-skeleton" />
        </span>
      )}
      <span className="skeleton skeleton-button" />
    </div>
  );
}
