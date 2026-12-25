// A sampled production answer is a candidate reference: shown until a human reviews it.
export function CandidateBadge() {
  return (
    <span className="badge badge-candidate" title="This expected answer came from production. Review it before trusting it.">
      Needs review
    </span>
  );
}
