/**
 * The review screen's rules that don't need React: which read fields a person still has to
 * confirm or change before saving, said in plain words.
 */

export const FIELD_WORDS: Record<string, string> = {
  vendor: "seller",
  issued_on: "date",
  currency: "currency",
  total: "total",
  tax: "tax",
};

/** Currencies offered when correcting one: rupees and dollars first, then the rest as listed. */
export function currencyChoices<T extends string>(all: readonly T[]): T[] {
  const first = (["PKR", "USD"] as const).filter((code) => all.includes(code as T)) as T[];
  return [...first, ...all.filter((code) => !first.includes(code))];
}

/** "Check the date first." / "Check the date and currency first." / null when nothing is left. */
export function leftToCheck(unsure: readonly string[]): string | null {
  const words = unsure.map((name) => FIELD_WORDS[name] ?? name);
  if (words.length === 0) return null;
  const list =
    words.length === 1 ? words[0] : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
  return `Confirm or change the ${list} first.`;
}

/** Why Save is off, in the order a person would fix things. null means saving is allowed. */
export function whySaveIsOff(state: {
  unsure: readonly string[];
  canSave: boolean;
  waitingForChoice: boolean;
  projects: number;
  sharesAddUp: boolean;
}): string | null {
  const left = leftToCheck(state.unsure);
  if (left) return left;
  if (!state.canSave) return "This receipt can't be saved yet.";
  if (state.waitingForChoice) return "Choose the bank payment first.";
  if (state.projects === 0) return "Choose a project first.";
  if (!state.sharesAddUp) return "The shares must add up to 100%.";
  return null;
}
