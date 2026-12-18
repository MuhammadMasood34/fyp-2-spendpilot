const AFTER_SIGN_IN = ["/inbox", "/projects", "/transactions", "/team", "/invite", "/new-organization"] as const;

/** Where to go after signing in. Only our own pages, so a link cannot send people elsewhere. */
export function nextPage(wanted: unknown): (typeof AFTER_SIGN_IN)[number] {
  return AFTER_SIGN_IN.find((page) => page === wanted) ?? "/inbox";
}
