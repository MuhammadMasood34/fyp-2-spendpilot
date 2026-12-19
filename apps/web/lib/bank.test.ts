import { describe, expect, it } from "vitest";
import type { MatchReasons } from "./api/client";
import { matchSentences, missingRateWords, PROBLEM_WORDS, ratePair } from "./bank-words";

const pkr = (amount_minor: number) => ({
  amount_minor,
  currency: "PKR" as const,
});
const usd = (amount_minor: number) => ({
  amount_minor,
  currency: "USD" as const,
});
const account = {
  id: "a",
  name: "Card",
  currency: "PKR" as const,
  last4: "4242",
  kind: "bank" as const,
  version: 1,
};
const charge = (amount_minor: number, posted_on = "2026-12-14") => ({
  id: "c",
  posted_on,
  description: "CLOUDHARBOR.EXAMPLE SG",
  amount: pkr(amount_minor),
  account,
});
const reasons = (change: Partial<MatchReasons>): MatchReasons => ({
  amount: "exact",
  vendor: "alike",
  days: 0,
  converted: null,
  fee: null,
  fee_bp: null,
  usual_fee: false,
  confident: false,
  rate: null,
  ...change,
});
const rate = {
  on: "2026-12-08",
  base: "USD",
  quote: "PKR",
  rate: "281.5",
  source: "State Bank of Pakistan",
} as const;

describe("matchSentences", () => {
  it("explains the rate, the fee and the day the rate is from", () => {
    const said = matchSentences(
      usd(63842),
      charge(18510700),
      reasons({
        amount: "converted",
        converted: pkr(17971523),
        fee: pkr(539177),
        fee_bp: 300,
        rate,
      }),
    );
    expect(said.join(" ")).toBe(
      "$638.42 is Rs 179,715.23 at 281.5 PKR to 1 USD. The bank took Rs 185,107 on 14 Dec 2026. " +
        "The difference of Rs 5,391.77 is a 3.0% card fee. " +
        "The rate is from 8 Dec 2026 (State Bank of Pakistan), the latest before that day.",
    );
  });

  it("names only the source when the rate is from the charge's own day", () => {
    const own = reasons({
      amount: "converted",
      converted: pkr(100),
      fee_bp: 0,
      rate,
    });
    expect(matchSentences(usd(1), charge(100, "2026-12-08"), own).join(" ")).toContain(
      "The rate is from State Bank of Pakistan.",
    );
  });

  it("says when the bank took the same", () => {
    expect(matchSentences(pkr(2365000), charge(2365000), reasons({}))).toEqual([
      "The bank took the same amount on 14 Dec 2026, Rs 23,650.",
    ]);
  });

  it("writes a refund without a minus", () => {
    const back = reasons({
      amount: "converted",
      converted: pkr(-703750),
      fee: pkr(-50),
      fee_bp: 0,
      rate,
    });
    const said = matchSentences(usd(-2500), charge(-703800), back).join(" ");
    expect(said).toContain("$25.00 is Rs 7,037.50");
    expect(said).toContain("The bank gave back Rs 7,038");
    expect(said).toContain("There is no card fee.");
  });

  it("says there is no rate instead of guessing", () => {
    const said = matchSentences(usd(100), charge(28150), reasons({ amount: "no_rate" })).join(" ");
    expect(said).toContain("No rate for this date, 14 Dec 2026");
  });

  it("says how far apart two amounts are, and that the vendor is another", () => {
    const off = reasons({
      amount: "different",
      vendor: "different",
      fee: pkr(-5000),
    });
    expect(matchSentences(pkr(2365000), charge(2360000), off)).toEqual([
      "The bank took Rs 23,600 on 14 Dec 2026, Rs 50 less than the receipt.",
      "The bank's text doesn't point to this vendor.",
    ]);
  });
});

it("keeps it short when the amount doesn't fit", () => {
  const off = reasons({
    amount: "different",
    converted: pkr(8399960),
    fee: pkr(-7820060),
    fee_bp: -9310,
    rate,
  });
  expect(matchSentences(usd(29840), charge(579900, "2026-12-12"), off)).toEqual([
    "The bank took Rs 5,799 on 12 Dec 2026, which doesn't fit $298.40 at 281.5 PKR to 1 USD.",
  ]);
});

it("names the dates that need a rate", () => {
  const missing = { base: "USD" as const, quote: "PKR" as const };
  expect(missingRateWords({ ...missing, dates: ["2026-12-14"] })).toBe(
    "The rate service has no rate for this date: 14 Dec 2026.",
  );
  expect(missingRateWords({ ...missing, dates: ["2026-11-04", "2026-12-01"] })).toBe(
    "The rate service has no rate for these dates: 4 Nov 2026, 1 Dec 2026.",
  );
});

it("has a sentence for every row that can't be read", () => {
  for (const text of Object.values(PROBLEM_WORDS)) expect(text).toMatch(/^[A-Z].+\.$/);
});

it("says a rate the way people do, with rupees last", () => {
  expect(ratePair({ base: "PKR", quote: "USD", dates: [] })).toEqual(["USD", "PKR"]);
  expect(ratePair({ base: "USD", quote: "PKR", dates: [] })).toEqual(["USD", "PKR"]);
  expect(ratePair({ base: "EUR", quote: "USD", dates: [] })).toEqual(["EUR", "USD"]);
});
