/**
 * Money in the browser: whole minor units and a currency code, never a float.
 * Parsing and writing amounts work on the digits as text.
 */
import type { components } from "@/lib/api/schema";

export type Currency = components["schemas"]["Currency"];
export type Money = components["schemas"]["Money"];

type Style = { name: string; symbol: string; digits: number; hideZeroDecimals?: boolean };

// TypeScript fails the build if the API adds a currency that is missing here.
export const CURRENCIES: Record<Currency, Style> = {
  PKR: { name: "Pakistani rupee", symbol: "Rs ", digits: 2, hideZeroDecimals: true },
  USD: { name: "US dollar", symbol: "$", digits: 2 },
  EUR: { name: "Euro", symbol: "€", digits: 2 },
  GBP: { name: "British pound", symbol: "£", digits: 2 },
  AED: { name: "UAE dirham", symbol: "AED ", digits: 2 },
  SAR: { name: "Saudi riyal", symbol: "SAR ", digits: 2 },
  INR: { name: "Indian rupee", symbol: "₹", digits: 2 },
  SGD: { name: "Singapore dollar", symbol: "S$", digits: 2 },
  CAD: { name: "Canadian dollar", symbol: "CA$", digits: 2 },
  AUD: { name: "Australian dollar", symbol: "A$", digits: 2 },
};

/** The same limit the API uses. */
const MAX_MINOR = 10 ** 15;

/** Split minor units into the digits before and after the decimal point. */
function parts(amountMinor: number, digits: number): [whole: string, fraction: string] {
  if (!Number.isSafeInteger(amountMinor)) throw new RangeError("Money must be a whole number");
  const text = String(Math.abs(amountMinor)).padStart(digits + 1, "0");
  return [text.slice(0, text.length - digits), text.slice(text.length - digits)];
}

/** "$1,200.00". With trim, a whole amount loses its decimals: "$1,200". */
export function formatMoney(money: Money, { trim = false } = {}): string {
  const style = CURRENCIES[money.currency];
  const [whole, fraction] = parts(money.amount_minor, style.digits);
  const grouped = whole.replace(/\B(?=(\d{3})+$)/g, ",");
  const plain = /^0*$/.test(fraction) && (trim || style.hideZeroDecimals);
  const sign = money.amount_minor < 0 ? "-" : "";
  return `${sign}${style.symbol}${grouped}${plain ? "" : `.${fraction}`}`;
}

/** "$1,200" for a summary: rounded to whole units, half away from zero, in integer arithmetic. */
export function formatRounded(money: Money): string {
  const unit = 10 ** CURRENCIES[money.currency].digits;
  const sign = money.amount_minor < 0 ? -1 : 1;
  const whole = Math.floor((Math.abs(money.amount_minor) + unit / 2) / unit) * unit * sign;
  return formatMoney({ amount_minor: whole, currency: money.currency }, { trim: true });
}

/** What to put in an input when editing an amount: "1200.50". */
export function moneyToInput(money: Money | null): string {
  if (!money) return "";
  const [whole, fraction] = parts(money.amount_minor, CURRENCIES[money.currency].digits);
  return /^0*$/.test(fraction) ? whole : `${whole}.${fraction}`;
}

/**
 * Read a typed amount. Empty is null. Anything unclear is undefined, so nobody has to guess.
 * Fields on a receipt show the symbol and can be negative, for refunds. Pass receipt for those.
 */
export function parseMoney(
  input: string,
  currency: Currency,
  { receipt = false } = {},
): Money | null | undefined {
  let text = input.trim();
  let negative = false;
  if (receipt) {
    const symbol = CURRENCIES[currency].symbol.trim();
    negative = text.startsWith("-");
    if (negative) text = text.slice(1).trim();
    if (text.startsWith(symbol)) text = text.slice(symbol.length).trim();
  }
  if (text === "") return negative ? undefined : null;
  // Commas may group thousands (1,200,000) or lakhs (12,00,000). "12,50" is refused as unclear.
  const match = /^(\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.(\d+))?$/.exec(text);
  if (!match) return undefined;
  const { digits } = CURRENCIES[currency];
  const fraction = match[2] ?? "";
  if (fraction.length > digits) return undefined;
  const amount = Number(match[1]!.replaceAll(",", "") + fraction.padEnd(digits, "0"));
  if (amount > MAX_MINOR) return undefined;
  return { amount_minor: negative && amount !== 0 ? -amount : amount, currency };
}
