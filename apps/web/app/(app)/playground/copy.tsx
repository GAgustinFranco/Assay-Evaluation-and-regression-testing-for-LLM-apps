// Text shared with the loading screen, so nothing changes or moves when the real form replaces it.
export const PLAYGROUND_DESCRIPTION =
  "Try a prompt on a model before you save it or run it on a dataset. Nothing is stored.";

export const COST_NOTE = "Cost is an estimate at list prices. Free tiers and local models cost $0.";

export function VariableHint() {
  return (
    <p className="field-note">
      Write <code>{"{{name}}"}</code> to get a field for that part below.
    </p>
  );
}
