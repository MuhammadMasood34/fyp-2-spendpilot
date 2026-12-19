import type { Doubt, FieldName, InboxRow } from "@/lib/api/client";
import { isBeingRead } from "@/lib/inbox";

export const FIELD_WORDS: Record<FieldName, string> = {
  vendor: "Vendor",
  issued_on: "Date",
  currency: "Currency",
  total: "Total",
  tax: "Tax",
};

/** Why a field needs a person. TypeScript fails the build if the API adds one that is missing. */
export const DOUBT_WORDS: Record<Doubt, string> = {
  missing: "It wasn't found on the receipt.",
  not_readable: "What's printed couldn't be understood.",
  hard_to_read: "It's hard to read in the photo.",
  no_quote: "It isn't clear where on the receipt this came from.",
  not_on_page: "It doesn't match the text on the page.",
  quote_differs: "It doesn't match what's printed.",
  does_not_add_up: "The lines and tax don't add up to the total.",
  not_confirmed: "It was read once, and nothing else confirms it.",
  reads_disagree: "Two readings gave different answers.",
  date_ambiguous: "The day and month could be the other way around.",
  date_in_future: "This date hasn't happened yet.",
  date_too_old: "This is more than a year ago.",
  currency_unclear: "The receipt doesn't clearly say which currency.",
};

type Row = Pick<InboxRow, "status" | "possible_duplicate" | "unsure" | "match">;

/** One receipt's state, in the few words the list has room for. */
export function stateWords({ status, possible_duplicate, unsure, match }: Row): string {
  if (status === "uploaded") return "Waiting to be read";
  if (status === "checking") return "Checking";
  if (isBeingRead(status)) return "Reading";
  if (status === "failed") return "Couldn't be read";
  if (status === "duplicate") return "Removed as a duplicate";
  if (status === "rejected") return "Put away";
  if (status === "approved") return "Approved";
  if (possible_duplicate) return "Possible duplicate";
  if (unsure.length === 0) {
    if (match === "confirmed") return "Matched to the bank";
    return match === "proposed" ? "Bank match to confirm" : "Everything is clear";
  }
  const [first, second] = unsure.map((name) => FIELD_WORDS[name]);
  if (unsure.length === 1) return `${first} needs a check`;
  if (unsure.length === 2) return `${first} and ${second!.toLowerCase()} need a check`;
  return `${unsure.length} things need a check`;
}

/** For a receipt that has waited over 30 seconds to be read. */
export function slowWords(readerRunning: boolean): string {
  return readerRunning
    ? "This is taking longer than usual. You can try again."
    : "This is taking longer than usual: the reader isn't running at the moment. It starts again by itself, and this receipt keeps its place.";
}
