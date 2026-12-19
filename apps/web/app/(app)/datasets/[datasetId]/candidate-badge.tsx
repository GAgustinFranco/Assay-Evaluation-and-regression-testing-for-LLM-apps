// A sampled production answer is a candidate reference: shown until a human reviews it.
export function CandidateBadge() {
  return (
    <span className="badge badge-candidate" title="Production answer used as expected answer: review it before trusting it">
      Candidate · review
    </span>
  );
}
