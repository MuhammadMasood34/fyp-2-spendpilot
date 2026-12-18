import { describe, expect, it } from "vitest";
import { formatShare, parseShare, sharesTotal, splitChoice, type Row } from "./split-words";

describe("parseShare", () => {
  it.each([
    ["50", 5000],
    ["33.33", 3333],
    ["0", 0],
    ["100", 10000],
    [" 12.5 ", 1250],
    ["", 0],
  ])("reads %s as %i basis points", (text, bp) => expect(parseShare(text)).toBe(bp));

  it.each(["abc", "100.01", "-5", "1.234", "1e2"])("refuses %s", (text) =>
    expect(parseShare(text)).toBeUndefined(),
  );
});

describe("formatShare", () => {
  it.each([
    [5000, "50%"],
    [3333, "33.33%"],
    [1250, "12.5%"],
    [10000, "100%"],
  ])("writes %i as %s", (bp, text) => expect(formatShare(bp)).toBe(text));
});

describe("splitChoice", () => {
  const rows: Row[] = [
    { projectId: "a", share: "50" },
    { projectId: "b", share: "50" },
    { projectId: "c", share: "0" },
  ];

  it("leaves out projects with no share", () => {
    expect(splitChoice("percentage", rows)).toEqual({
      method: "percentage",
      parts: [
        { project_id: "a", share_bp: 5000 },
        { project_id: "b", share_bp: 5000 },
      ],
    });
  });

  it("is nothing while a share can't be read", () => {
    expect(splitChoice("percentage", [{ projectId: "a", share: "x" }])).toBeNull();
  });

  it("adds the shares up in basis points, never as floats", () => {
    expect(sharesTotal([{ projectId: "a", share: "33.33" }, { projectId: "b", share: "66.67" }])).toBe(
      10000,
    );
  });
});
