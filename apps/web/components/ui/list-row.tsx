import type { ReactNode } from "react";

type Props = { title: ReactNode; detail?: ReactNode; leading?: ReactNode; trailing?: ReactNode };

/** One line of a list: what it is, a gray detail under it, and an amount or action at the end. */
export function ListRow({ title, detail, leading, trailing }: Props) {
  return (
    <li className="flex w-full items-center gap-3 border-t border-line py-2.5 first:border-t-0">
      {leading}
      <div className="min-w-0 flex-1">
        <div className="truncate">{title}</div>
        {detail && <div className="truncate text-small text-ink-2">{detail}</div>}
      </div>
      {trailing}
    </li>
  );
}
