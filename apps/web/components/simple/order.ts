/** Client projects first, in the order they were given colors, then the company's own. */
export function byProject(
  a: { client_id?: string | null; color_slot?: number | null; name: string },
  b: { client_id?: string | null; color_slot?: number | null; name: string },
): number {
  const own = Number(!a.client_id) - Number(!b.client_id);
  if (own) return own;
  const slot = (a.color_slot ?? 99) - (b.color_slot ?? 99);
  return slot || a.name.localeCompare(b.name);
}
