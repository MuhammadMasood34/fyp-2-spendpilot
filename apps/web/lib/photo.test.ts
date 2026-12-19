import { describe, expect, it } from "vitest";
import { accepted, isHeic } from "./photo";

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
