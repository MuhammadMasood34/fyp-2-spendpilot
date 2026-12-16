import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { projectColor } from "./project-color";
import { SplitBar } from "./split-bar";

describe("SplitBar", () => {
  it("says every share in words, not only in color", () => {
    const html = renderToStaticMarkup(
      <SplitBar
        parts={[
          { name: "Harbor", colorSlot: 1, shareBp: 5550 },
          { name: "Fourth project", colorSlot: null, shareBp: 4450 },
        ]}
      />,
    );
    expect(html).toContain('aria-label="Harbor 55.5%, Fourth project 44.5%"');
    expect(html).toContain("width:55.5%");
    expect(html).toContain("bg-project-none");
  });

  it("says when there is no project", () =>
    expect(renderToStaticMarkup(<SplitBar parts={[]} />)).toContain("No project yet"));

  it("has three project colors and gray for the rest", () =>
    expect([1, 2, 3, 4, null].map(projectColor)).toEqual([
      "bg-project-1",
      "bg-project-2",
      "bg-project-3",
      "bg-project-none",
      "bg-project-none",
    ]));
});
