# ADR 0005 — Judge calibration against a single human annotator

- Status: accepted (T15-T16), recorded at release (T25)
- Date: 2026-12-09

## Context

An LLM judge is only useful if it agrees with people. Proper calibration uses several annotators,
inter-annotator agreement and adjudication. This is a one-person portfolio project with no budget for
labellers.

## Decision

Calibrate against one annotator (the owner), and measure that annotator's own reliability:
- Blind review: labels (correct / partial / incorrect) are given without seeing the judge score or model.
- Judge vs human: percent agreement, Cohen's kappa and a confusion matrix per rubric version
  (judge scores in [1/3, 2/3] read as "partial").
- Test-retest: the same person relabels a sample later; their own kappa is the ceiling the judge can
  reasonably reach.

## Reasons

- Kappa corrects for chance agreement, which matters with skewed classes (most answers correct).
- Retest makes the single-annotator weakness measurable instead of hidden.
- Per-rubric-version numbers show whether a rubric change (v1 -> v2) actually moved agreement.

## Consequences

- The judge is calibrated to one person's taste; results are a lower bound on how much we know, and the case
  study states this limitation.
- Small samples give wide uncertainty on kappa; we report sample sizes next to every number.
- Adding annotators later needs no schema change (labels are stored per labeller); inter-annotator kappa
  would reuse the same functions.
