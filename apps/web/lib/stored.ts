import { useSyncExternalStore } from "react";

const listeners = new Set<() => void>();

/** A small value kept in the browser. Reading it can fail in private windows, and that is fine. */
export function stored(area: "localStorage" | "sessionStorage", name: string) {
  const read = () => {
    try {
      return window[area].getItem(name);
    } catch {
      return null;
    }
  };
  const write = (value: string | null) => {
    try {
      if (value === null) window[area].removeItem(name);
      else window[area].setItem(name, value);
    } catch {
      // Nothing to do: the choice lasts until the page is reloaded.
    }
    for (const listener of listeners) listener();
  };
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => void listeners.delete(listener);
  };
  const useValue = () => useSyncExternalStore(subscribe, read, () => null);
  return { read, write, useValue };
}

/** The organization last chosen on this device. The API checks membership on every request. */
export const chosenOrganization = stored("localStorage", "spendpilot.organization");

/** The token from an invitation link, kept while the person signs in. This tab only. */
export const heldInvitation = stored("sessionStorage", "spendpilot.invitation");
