/**
 * Shares in the split editor. A share is typed as a percentage with up to two decimals and kept
 * as whole basis points: 10,000 is the whole. The amounts always come from the API.
 */
import type { components } from "@/lib/api/schema";

type Schemas = components["schemas"];
export type SplitIn = Schemas["SplitIn"];
export type SplitMethod = Schemas["SplitMethod"];

export const WHOLE = 10_000;

/** One project's row in the editor: what was typed. */
export type Row = { projectId: string; share: string };

/** "33.33" is 3333. Empty is 0. Anything unclear is undefined, so nothing is guessed. */
export function parseShare(text: string): number | undefined {
  const trimmed = text.trim();
  if (trimmed === "") return 0;
  const match = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(trimmed);
  if (!match) return undefined;
  const bp = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
  return bp <= WHOLE ? bp : undefined;
}

/** 3333 is "33.33%", 5000 is "50%". */
export function formatShare(bp: number): string {
  const whole = Math.trunc(bp / 100);
  const part = bp % 100;
  if (part === 0) return `${whole}%`;
  return `${whole}.${String(part).padStart(2, "0").replace(/0$/, "")}%`;
}

/** The typed share, for an input. */
export const shareToInput = (bp: number) => formatShare(bp).slice(0, -1);

export function sharesTotal(rows: Row[]): number | undefined {
  let total = 0;
  for (const row of rows) {
    const bp = parseShare(row.share);
    if (bp === undefined) return undefined;
    total += bp;
  }
  return total;
}

/** What to send for typed percentages. Null while something can't be read. */
export function splitChoice(method: "percentage", rows: Row[]): SplitIn | null {
  const parts = [];
  for (const row of rows) {
    const bp = parseShare(row.share);
    if (bp === undefined) return null;
    if (bp > 0) parts.push({ project_id: row.projectId, share_bp: bp });
  }
  return { method, parts };
}

export const METHOD_WORDS: Record<SplitMethod, string> = {
  percentage: "Fixed shares",
  amount: "Fixed amounts",
  equal: "Equal shares",
  headcount: "By headcount",
  by_line: "By receipt line",
};

export const SOURCE_WORDS: Record<Schemas["SuggestionSource"], string> = {
  rule: "From your rule",
  lines: "From the receipt's lines",
  last_splits: "Like the last three",
  uploader: "From whoever added it",
  headcount: "By headcount",
};
