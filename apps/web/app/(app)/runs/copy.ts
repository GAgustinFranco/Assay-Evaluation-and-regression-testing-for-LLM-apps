// Text shared by the runs pages and their loading skeletons, so it takes the same space in both.
export const RUNS_DESCRIPTION = "Each run sends every dataset case to a model N times, then scores the outputs.";

export const metricsCaption = (confidence: number) =>
  `Each streak is a ${Math.round(confidence * 100)}% bootstrap interval over cases, with a mark at the mean.`;
