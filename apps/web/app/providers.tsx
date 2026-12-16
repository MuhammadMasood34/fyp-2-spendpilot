"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ToastProvider } from "@/components/ui/toast";
import { ApiError } from "@/lib/api/errors";
import { useSession } from "@/lib/session";

function Queries({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            // Asking again helps when the connection dropped, not when the answer was no.
            retry: (count, error) =>
              count < 2 && (!(error instanceof ApiError) || error.status === 0 || error.status >= 500),
          },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

export function Providers({ children }: { children: ReactNode }) {
  const session = useSession();
  // A new person gets an empty cache, so nothing of the last one can show.
  return (
    <Queries key={session.status === "signed-in" ? session.userId : "nobody"}>
      <ToastProvider>{children}</ToastProvider>
    </Queries>
  );
}
