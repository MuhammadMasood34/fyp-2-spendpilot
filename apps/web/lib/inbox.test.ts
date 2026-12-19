import { describe, expect, it } from "vitest";
import { DOUBT_WORDS, slowWords, stateWords } from "./inbox-words";
import { accepted, isHeic } from "./photo";

describe("stateWords", () => {
  const ready = { status: "ready", possible_duplicate: false, unsure: [], match: null } as const;
  const words = (change: object) => stateWords({ ...ready, unsure: [], ...change });

  it.each([
    [{}, "Everything is clear"],
    [{ status: "needs_check", unsure: ["total"] }, "Total needs a check"],
    [{ status: "needs_check", unsure: ["issued_on", "total"] }, "Date and total need a check"],
    [{ status: "needs_check", unsure: ["vendor", "issued_on", "total"] }, "3 things need a check"],
    [{ status: "needs_check", unsure: ["total"], possible_duplicate: true }, "Possible duplicate"],
    [{ match: "proposed" }, "Bank match to confirm"],
    [{ match: "confirmed" }, "Matched to the bank"],
    [{ status: "needs_check", unsure: ["total"], match: "proposed" }, "Total needs a check"],
    [{ status: "failed" }, "Couldn't be read"],
    [{ status: "duplicate" }, "Removed as a duplicate"],
    [{ status: "uploaded" }, "Waiting to be read"],
  ])("says what happened for %j", (change, text) => expect(words(change)).toBe(text));

  it("has a sentence for every doubt", () => {
    for (const text of Object.values(DOUBT_WORDS)) expect(text).toMatch(/^[A-Z].+\.$/);
  });
});

describe("slowWords", () => {
  it("says it is slow and offers a retry", () =>
    expect(slowWords(true)).toBe("This is taking longer than usual. You can try again."));
  it("says plainly when nothing is reading", () =>
    expect(slowWords(false)).toMatch(/^This is taking longer than usual: the reader isn't running/));
});

describe("HEIC", () => {
  const file = (brand: string) => new Blob([new Uint8Array(4), `ftyp${brand}`, new Uint8Array(20)]);
  it.each(["heic", "heix", "mif1"])("knows %s from its first bytes", async (brand) =>
    expect(await isHeic(file(brand))).toBe(true),
  );
  it("leaves other files alone", async () => {
    expect(await isHeic(new Blob(["%PDF-1.7 and the rest"]))).toBe(false);
    expect(await isHeic(file("mp42"))).toBe(false);
    expect(await isHeic(new Blob([]))).toBe(false);
  });
  it("is not offered to phones, which then convert it themselves", () => {
    expect(accepted(true)).not.toContain("hei");
    expect(accepted(false)).toContain(".heic");
  });
});
