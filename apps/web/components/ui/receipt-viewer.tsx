"use client";

import { useState } from "react";
import { cn } from "./cn";
import { Skeleton } from "./states";

export type Mark = { name: string; page: number; x: number; y: number; width: number; height: number };

type Props = {
  name: string;
  pages: string[];
  /** Unsure fields, in ten-thousandths of the page. Photos have none. */
  marks: Mark[];
  onBroken: () => void;
};

/** The real pages, with unsure fields marked on them. */
export const ReceiptViewer = ({ name, pages, marks, onBroken }: Props) => (
  <div className="flex w-full flex-col items-center gap-5">
    {pages.map((src, index) => (
      <Page
        key={index}
        src={src}
        alt={pages.length > 1 ? `${name}, page ${index + 1}` : name}
        marks={marks.filter(({ page }) => page === index + 1)}
        onBroken={onBroken}
      />
    ))}
  </div>
);

function Page({ src, alt, marks, onBroken }: { src: string; alt: string; marks: Mark[]; onBroken: () => void }) {
  // Links are renewed every few minutes. Keep the picture that already loaded, so nothing flickers.
  const [loaded, setLoaded] = useState<string | null>(null);
  return (
    <div className={cn("relative w-[min(620px,100%)] shadow-dialog", !loaded && "min-h-105")}>
      {!loaded && <Skeleton className="absolute inset-0" />}
      {/* eslint-disable-next-line @next/next/no-img-element -- a private link, not ours to optimize */}
      <img
        src={loaded ?? src}
        alt={alt}
        className={cn("relative block w-full rounded-[2px]", !loaded && "opacity-0")}
        onLoad={() => setLoaded((last) => last ?? src)}
        onError={onBroken}
      />
      {loaded &&
        marks.map(({ name, x, y, width, height }) => (
          <span
            key={name}
            aria-hidden
            className="absolute rounded-[2px] bg-[#F54E0024] shadow-[0_0_0_3px_#F54E0024]"
            style={{
              left: `${x / 100}%`,
              top: `${y / 100}%`,
              width: `${width / 100}%`,
              height: `${height / 100}%`,
            }}
          />
        ))}
    </div>
  );
}
