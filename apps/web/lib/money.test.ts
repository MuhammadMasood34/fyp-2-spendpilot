import { describe, expect, it } from "vitest";
import { CURRENCIES, formatMoney, moneyToInput, parseMoney, type Currency } from "./money";

const usd = (amount_minor: number) => ({ amount_minor, currency: "USD" as const });

describe("formatMoney", () => {
  it.each([
    [0, "$0.00"],
    [5, "$0.05"],
    [63842, "$638.42"],
    [120000, "$1,200.00"],
    [123456789012, "$1,234,567,890.12"],
    [-7200, "-$72.00"],
  ])("writes %i as %s", (amount, text) => expect(formatMoney(usd(amount))).toBe(text));

  it("drops zero decimals when trimmed, but never real ones", () => {
    expect(formatMoney(usd(120000), { trim: true })).toBe("$1,200");
    expect(formatMoney(usd(120050), { trim: true })).toBe("$1,200.50");
  });

  it("writes rupees the way the prototype does", () => {
    expect(formatMoney({ amount_minor: 2365000, currency: "PKR" })).toBe("Rs 23,650");
    expect(formatMoney({ amount_minor: 2365050, currency: "PKR" })).toBe("Rs 23,650.50");
  });

  it("refuses a float", () => expect(() => formatMoney(usd(12.5))).toThrow(RangeError));
});

describe("parseMoney", () => {
  it.each([
    ["1200", 120000],
    ["1,200.50", 120050],
    [" 1200.5 ", 120050],
    ["0.07", 7],
    ["12,00,000", 120000000],
    ["1,200,000", 120000000],
    // 0.1 + 0.2, 1.005 and friends go wrong with floats.
    ["1.15", 115],
    ["8.29", 829],
    ["4503599627370.49", 450359962737049],
  ])("reads %j as %i", (text, amount) => expect(parseMoney(text, "USD")).toEqual(usd(amount)));

  it.each(["abc", "12,50", "1.200,50", "1.234", "-5", "$5", "1e3", "1,2", ".5", "99999999999999999"])(
    "refuses %j instead of guessing",
    (text) => expect(parseMoney(text, "USD")).toBeUndefined(),
  );

  it("treats empty as not set", () => expect(parseMoney("  ", "USD")).toBeNull());

  it("reads back what it writes, for every currency", () => {
    for (const currency of Object.keys(CURRENCIES) as Currency[]) {
      for (const amount_minor of [0, 1, 99, 100, 829, 123456, 10 ** 15]) {
        const money = { amount_minor, currency };
        expect(parseMoney(moneyToInput(money), currency)).toEqual(money);
      }
    }
  });
});
