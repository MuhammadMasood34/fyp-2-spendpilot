import Link from "next/link";
import { buttonClass } from "@/components/ui/button";
import { Message } from "@/components/ui/states";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-[1120px] px-10 max-[760px]:px-4">
      <Message
        title="There is no page at this address."
        detail="The link may be old or mistyped."
        action={
          <Link href="/receipts" className={buttonClass("primary")}>
            Go to projects
          </Link>
        }
      />
    </main>
  );
}
