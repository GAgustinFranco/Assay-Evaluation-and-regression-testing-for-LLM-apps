// Shared by the version tables of datasets and prompts.

/** Versions listed before "Show all": the recent ones are what people come back for. */
export const RECENT_VERSIONS = 5;

/** The newest versions, or all of them when asked for or when the selected one would be left out. */
export function visibleVersions<T extends { version: number }>(newestFirst: T[], selected: number, all: boolean): T[] {
  const recent = newestFirst.slice(0, RECENT_VERSIONS);
  const hidden = newestFirst.slice(RECENT_VERSIONS).some((item) => item.version === selected);
  return all || hidden ? newestFirst : recent;
}

/** Text this long is cut in tables, with a button to show the rest. Decided by length, so the server knows too. */
export function isLongText(text: string, lines = 4): boolean {
  return text.length > lines * 80 || text.split("\n", lines + 2).length > lines + 1;
}
