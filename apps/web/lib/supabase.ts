import { createClient, type SupabaseClient } from "@supabase/supabase-js";

let client: SupabaseClient | undefined;

/**
 * With NEXT_PUBLIC_SAME_ORIGIN set (make demo), sign-in goes to this page's own address, which
 * passes it on. So one link works on this Mac, on the network and through a public tunnel.
 */
function supabaseUrl(): string {
  if (process.env.NEXT_PUBLIC_SAME_ORIGIN === "1" && typeof window !== "undefined") {
    return window.location.origin;
  }
  return process.env.NEXT_PUBLIC_SUPABASE_URL!;
}

/** Sign-in only. The browser never reads business data from Supabase. */
export function supabase(): SupabaseClient {
  client ??= createClient(
    supabaseUrl(),
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
  );
  return client;
}
