import { useSyncExternalStore } from "react";
import { supabase } from "@/lib/supabase";

export type Session =
  | { status: "loading" }
  | { status: "signed-out" }
  | { status: "signed-in"; userId: string };

const LOADING: Session = { status: "loading" };
const SIGNED_OUT: Session = { status: "signed-out" };

let current: Session = LOADING;
let started = false;
const listeners = new Set<() => void>();

function start() {
  started = true;
  supabase().auth.onAuthStateChange((_event, session) => {
    const userId = session?.user.id;
    if (current.status === "signed-in" && current.userId === userId) return;
    current = userId ? { status: "signed-in", userId } : SIGNED_OUT;
    for (const listener of listeners) listener();
  });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (!started) start();
  return () => void listeners.delete(listener);
}

/** Who is signed in. It updates in every open tab. */
export const useSession = (): Session =>
  useSyncExternalStore(
    subscribe,
    () => current,
    () => LOADING,
  );
