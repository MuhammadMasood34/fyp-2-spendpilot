import type { ComponentProps } from "react";
import { cn } from "./cn";

export const cardClass = "rounded-card border border-line bg-panel p-[18px]";

export function Card({ className, ...rest }: ComponentProps<"div">) {
  return <div className={cn(cardClass, className)} {...rest} />;
}
