import { describe, expect, it } from "vitest";
import { comparison, gridSteps, headline, needsLine, previousMonth, type Overview } from "./overview";

const usd = (amount_minor: number) => ({
  amount_minor,
  currency: "USD" as const,
});
const base: Overview = {
  month: "2026-12-01",
  months: ["2026-12-01"],
  total: usd(824_000),
  waiting_for_rate: 0,
  running: [100_00, 200_00, 300_00],
  last_month: [50_00, 250_00, 250_00, 900_00],
  needs: [],
  needs_count: 3,
  projects: [],
  unassigned: usd(0),
};

describe("the Overview's words", () => {
  it("opens with this month's total, or names an earlier month", () => {
    expect(headline("Northstar Labs", base, true)).toBe("Northstar Labs has spent $8,240 this month.");
    expect(headline("Northstar Labs", base, false)).toBe("Northstar Labs spent $8,240 in December 2026.");
  });

  it("says how many things are left, and which charges wait for a rate", () => {
    expect(needsLine(base)).toBe("3 things need you before December can close.");
    expect(needsLine({ ...base, needs_count: 1 })).toBe("1 thing needs you before December can close.");
    expect(needsLine({ ...base, needs_count: 0 })).toBe("Everything is matched and assigned.");
    expect(needsLine({ ...base, needs_count: 0, waiting_for_rate: 2 })).toBe(
      "Everything is matched and assigned. 2 charges are not counted yet: they need an exchange rate.",
    );
  });

  it("compares with last month on the same day", () => {
    expect(comparison(base, "USD")).toBe("$50 more than November at this point");
    expect(comparison({ ...base, running: [10_00, 20_00] }, "USD")).toBe(
      "$230 less than November at this point",
    );
    expect(comparison({ ...base, running: [50_00] }, "USD")).toBe("The same as November at this point");
    expect(comparison({ ...base, last_month: [0, 0] }, "USD")).toBeNull();
  });

  it("goes back a month across the new year", () => {
    expect(previousMonth("2026-01-01")).toBe("2025-12-01");
    expect(previousMonth("2026-12-01")).toBe("2026-11-01");
  });
});

describe("gridlines", () => {
  it("starts at zero and ends at or past the highest value", () => {
    expect(gridSteps([0, 8_240_00])).toEqual([0, 250_000, 500_000, 750_000, 1_000_000]);
    expect(gridSteps([])).toEqual([0]);
  });

  it("goes below zero when a refund takes the total there", () => {
    const steps = gridSteps([-30_00, 90_00]);
    expect(steps[0]).toBeLessThanOrEqual(-30_00);
    expect(steps.at(-1)).toBeGreaterThanOrEqual(90_00);
    expect(steps).toContain(0);
  });
});
