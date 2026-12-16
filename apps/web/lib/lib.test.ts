import { AuthError, AuthRetryableFetchError } from "@supabase/supabase-js";
import { describe, expect, it } from "vitest";
import { ApiError, hasCode, messageOf, toApiError } from "./api/errors";
import { keyMaker } from "./idempotency";
import { nextPage } from "./next-page";
import { signInMessage } from "./sign-in-errors";
import { formatDate, plural } from "./words";

describe("keyMaker", () => {
  it("reuses the key for the same details and changes it for new ones", () => {
    let count = 0;
    const key = keyMaker(() => `key-${++count}`);
    expect(key({ name: "A" })).toBe("key-1");
    expect(key({ name: "A" })).toBe("key-1");
    expect(key({ name: "B" })).toBe("key-2");
  });
});

describe("nextPage", () => {
  it("allows our own pages", () => expect(nextPage("/invite")).toBe("/invite"));
  it.each(["https://evil.example", "//evil.example", "/\\evil.example", "javascript:x", ["/team"], undefined])(
    "sends %j to projects",
    (wanted) => expect(nextPage(wanted)).toBe("/projects"),
  );
});

describe("errors", () => {
  it("keeps the API's message and field", () => {
    const error = toApiError(409, { code: "stale_version", message: "Changed.", field: "name" });
    expect([error.status, error.message, error.field]).toEqual([409, "Changed.", "name"]);
    expect(hasCode(error, "stale_version")).toBe(true);
  });
  it.each([null, "<html>", {}, { code: 1, message: 2 }])("does not show a body like %j", (body) =>
    expect(toApiError(502, body).message).toBe("Something went wrong. Try again in a moment."),
  );
  it("never shows an unexpected error's own text", () => {
    expect(messageOf(new TypeError("x is undefined"))).not.toContain("undefined");
    expect(messageOf(new ApiError(1, "a", "Shown."))).toBe("Shown.");
  });
  it("explains sign-in problems in our own words", () => {
    expect(signInMessage(new AuthError("raw text", 400, "invalid_credentials"))).toContain("don't match");
    expect(signInMessage(new AuthError("raw text", 400, "brand_new_code"))).not.toContain("raw text");
    expect(signInMessage(new AuthRetryableFetchError("raw text", 0))).toContain("can't reach");
  });
});

describe("words", () => {
  it("counts", () => {
    expect(plural(1, "project")).toBe("1 project");
    expect(plural(1200, "project")).toBe("1,200 projects");
  });
  it("uses the organization's time zone for dates", () => {
    expect(formatDate("2026-12-16T20:30:00Z", "Asia/Karachi")).toBe("17 Dec 2026");
    expect(formatDate("2026-12-16T20:30:00Z", "UTC")).toBe("16 Dec 2026");
  });
});
