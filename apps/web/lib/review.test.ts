import { describe, expect, it } from "vitest";
import { currencyChoices, leftToCheck, whySaveIsOff } from "./review";

const ready = { unsure: [], canSave: true, waitingForChoice: false, projects: 1, sharesAddUp: true };

describe("leftToCheck", () => {
  it("names every unsure field in plain words", () => {
    expect(leftToCheck(["issued_on"])).toBe("Confirm or change the date first.");
    expect(leftToCheck(["issued_on", "currency"])).toBe("Confirm or change the date and currency first.");
    expect(leftToCheck(["vendor", "issued_on", "total"])).toBe(
      "Confirm or change the seller, date and total first.",
    );
    expect(leftToCheck([])).toBeNull();
  });
});

describe("whySaveIsOff", () => {
  it("keeps Save off until every unsure field is confirmed or changed", () => {
    expect(whySaveIsOff({ ...ready, unsure: ["issued_on", "currency"], canSave: false })).toBe(
      "Confirm or change the date and currency first.",
    );
    // One handled, one left: still off, and it says which.
    expect(whySaveIsOff({ ...ready, unsure: ["currency"], canSave: false })).toBe(
      "Confirm or change the currency first.",
    );
    // A seller or tax the reading wasn't sure of also waits, though the server only needs three.
    expect(whySaveIsOff({ ...ready, unsure: ["tax"] })).toBe("Confirm or change the tax first.");
    expect(whySaveIsOff(ready)).toBeNull();
  });

  it("then asks for the payment, a project and shares that add up", () => {
    expect(whySaveIsOff({ ...ready, waitingForChoice: true })).toBe("Choose the bank payment first.");
    expect(whySaveIsOff({ ...ready, projects: 0 })).toBe("Choose a project first.");
    expect(whySaveIsOff({ ...ready, sharesAddUp: false })).toBe("The shares must add up to 100%.");
  });
});

describe("currencyChoices", () => {
  it("puts rupees and dollars first", () => {
    expect(currencyChoices(["EUR", "USD", "GBP", "PKR"])).toEqual(["PKR", "USD", "EUR", "GBP"]);
  });
});
