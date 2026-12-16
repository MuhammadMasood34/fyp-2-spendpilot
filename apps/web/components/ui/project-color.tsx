import { cn } from "./cn";

// Written out in full so Tailwind can find them.
const COLORS: Record<number, string> = {
  1: "bg-project-1",
  2: "bg-project-2",
  3: "bg-project-3",
};

/** Only three projects have a color. The rest are gray, and always shown with their name. */
export const projectColor = (slot: number | null) =>
  (slot !== null && COLORS[slot]) || "bg-project-none";

export function ProjectDot({ slot }: { slot: number | null }) {
  return <span aria-hidden className={cn("size-2 flex-none rounded-full", projectColor(slot))} />;
}
