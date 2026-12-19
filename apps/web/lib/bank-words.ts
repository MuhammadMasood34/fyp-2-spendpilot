import type {
  ChargeStatus,
  Match,
  MatchReasons,
  MissingRate,
  Problem,
} from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatMoney, type Money } from "@/lib/money";
import { formatDay } from "@/lib/words";

type RateUsed = components["schemas"]["RateUsed"];
type ChargeBrief = components["schemas"]["ChargeBrief"];

/** Why a row can't be read. TypeScript fails the build if the API adds one that is missing. */
export const PROBLEM_WORDS: Record<Problem, string> = {
  no_date: "There is no date in this row.",
  unclear_date:
    "This date can't be real, or its day and month are the other way around.",
  future_date: "This date hasn't happened yet.",
  no_description: "There is no description.",
  no_amount: "There is no amount.",
  unclear_amount: "The amount isn't clear.",
  two_amounts: "It has money out and money in at once.",
};

export const CHARGE_WORDS: Record<
  ChargeStatus,
  { text: string; tone: "good" | "check" | "bad" }
> = {
  matched: { text: "Matched", tone: "good" },
  to_confirm: { text: "To review", tone: "check" },
  no_receipt: { text: "No receipt", tone: "bad" },
};

/** "281.5 PKR to 1 USD" */
export const rateWords = ({ rate, base, quote }: RateUsed) =>
  `${rate} ${quote} to 1 ${base}`;

const positive = (money: Money): Money => ({
  ...money,
  amount_minor: Math.abs(money.amount_minor),
});
const show = (money: Money) => formatMoney(positive(money));
/** Basis points as a percentage with one decimal: 300 is "3.0%". */
const percent = (bp: number) => {
  const tenths = Math.round(bp / 10);
  return `${Math.floor(tenths / 10)}.${tenths % 10}%`;
};

/** What the bank did, in one or more sentences made from the facts the matching saved. */
export function matchSentences(
  total: Money,
  charge: ChargeBrief,
  reasons: MatchReasons,
): string[] {
  const { amount, converted, fee, fee_bp, rate, vendor, usual_fee } = reasons;
  const day = formatDay(charge.posted_on);
  const refund = charge.amount.amount_minor < 0;
  const took = refund ? "gave back" : "took";
  const said: string[] = [];

  if (amount === "exact") {
    said.push(
      `The bank ${took} the same amount on ${day}, ${show(charge.amount)}.`,
    );
  } else if (amount === "rounded") {
    said.push(
      `The bank ${took} ${show(charge.amount)} on ${day}. It leaves out the decimals.`,
    );
  } else if (amount === "no_rate") {
    said.push(
      `No rate for this date, ${day}, so ${show(charge.amount)} can't be compared.`,
    );
  } else if (amount === "different" && rate) {
    said.push(
      `The bank ${took} ${show(charge.amount)} on ${day}, which doesn't fit ${show(total)} at ${rateWords(rate)}.`,
    );
  } else if (rate && converted) {
    said.push(`${show(total)} is ${show(converted)} at ${rateWords(rate)}.`);
    said.push(`The bank ${took} ${show(charge.amount)} on ${day}.`);
    if (amount === "converted" && fee && fee_bp) {
      said.push(
        `The difference of ${show(fee)} is a ${percent(fee_bp)} card fee.`,
      );
      if (usual_fee) said.push("This account usually takes the same.");
    } else {
      said.push("There is no card fee.");
    }
    said.push(
      rate.on !== charge.posted_on
        ? `The rate is from ${formatDay(rate.on)} (${rate.source}), the latest before that day.`
        : `The rate is from ${rate.source}.`,
    );
  } else if (fee) {
    const more =
      Math.abs(charge.amount.amount_minor) > Math.abs(total.amount_minor);
    said.push(
      `The bank ${took} ${show(charge.amount)} on ${day}, ${show(fee)} ${more ? "more" : "less"} than the receipt.`,
    );
  }

  if (vendor === "different")
    said.push("The bank's text doesn't point to this vendor.");
  if (vendor === "known")
    said.push("You confirmed this bank text for this vendor before.");
  return said;
}

export const matchText = (
  total: Money,
  { charge, reasons }: Pick<Match, "charge" | "reasons">,
) => matchSentences(total, charge, reasons).join(" ");

/** "No rate for this date: 14 Dec 2026." */
export const missingRateWords = ({ dates }: MissingRate) =>
  `The rate service has no rate for ${dates.length === 1 ? "this date" : "these dates"}: ${dates
    .slice(0, 4)
    .map(formatDay)
    .join(", ")}${dates.length > 4 ? ` and ${dates.length - 4} more` : ""}.`;

/** "Company card, 4242" */
export const accountWords = ({ name, last4 }: ChargeBrief["account"]) =>
  last4 ? `${name}, ${last4}` : name;

/** The way people say a rate: "1 USD = 276.90 PKR", never "1 PKR = 0.0036 USD". */
export function ratePair({ base, quote }: MissingRate): [MissingRate["base"], MissingRate["base"]] {
  if (base === "PKR") return [quote, base];
  if (quote === "PKR") return [base, quote];
  return [base, quote];
}
