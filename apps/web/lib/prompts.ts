// Prompt template helpers for the UI: which variables a template has, and which versions to compare.

const PLACEHOLDER = /\{\{(.*?)\}\}/g;

export interface TemplateCheck {
  variables: string[];
  /** Why the API would reject the template, or null. */
  problem: string | null;
}

/** Same rules as the API (app/services/prompts.py): `{{ name }}` on one line, name = letters, digits and _. */
export function checkTemplate(template: string): TemplateCheck {
  const variables = new Set<string>();
  let problem: string | null = null;
  for (const [placeholder, inner] of template.matchAll(PLACEHOLDER)) {
    const name = inner!.trim();
    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) variables.add(name);
    else problem ??= `${placeholder} is not a valid variable. Use letters, numbers and underscores.`;
  }
  if (template.replace(PLACEHOLDER, "").includes("{{")) {
    problem ??= "A {{ is never closed. Close it with }} on the same line.";
  }
  return { variables: [...variables], problem };
}

export interface TemplatePart {
  text: string;
  variable: boolean;
}

/** The template cut at its placeholders, to highlight them. */
export function templateParts(template: string): TemplatePart[] {
  return template
    .split(/(\{\{.*?\}\})/)
    .map((text, index) => ({ text, variable: index % 2 === 1 }))
    .filter((part) => part.text !== "");
}

/** Forms send line breaks as CRLF. Stored like that, every line would differ from a version saved through the API. */
export function normalizeNewlines(text: string): string {
  return text.replace(/\r\n?/g, "\n");
}

/** Without an explicit choice: what the selected version changed. Version 1 shows what came right after it. */
export function comparedVersions(selected: number, latest: number): { from: number; to: number } {
  const to = Math.min(latest, Math.max(2, selected));
  return { from: Math.max(1, to - 1), to };
}
