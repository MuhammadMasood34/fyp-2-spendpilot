import { cn } from "./cn";
import { projectColor } from "./project-color";

export type SplitPart = { name: string; colorSlot: number | null; shareBp: number };

const percent = (shareBp: number) => `${shareBp / 100}%`;

/** How a cost is shared between projects. Shares are basis points: 10,000 is the whole. */
export function SplitBar({ parts, className }: { parts: SplitPart[]; className?: string }) {
  const words = parts.map((part) => `${part.name} ${percent(part.shareBp)}`).join(", ");
  return (
    <div
      role="img"
      aria-label={words || "No project yet"}
      title={words || "No project yet"}
      className={cn("flex h-1.5 gap-0.5 overflow-hidden rounded-[3px] bg-selected", className)}
    >
      {parts.map((part) => (
        <span
          key={part.name}
          className={cn("h-full flex-none rounded-[2px]", projectColor(part.colorSlot))}
          style={{ width: percent(part.shareBp) }}
        />
      ))}
    </div>
  );
}
