/**
 * Gives a creating request its Idempotency-Key. Sending the same details again reuses the key, so a
 * retry after a lost connection cannot create a second copy. New details get a new key.
 */
export function keyMaker(random: () => string = () => crypto.randomUUID()) {
  let last: { body: string; key: string } | undefined;
  return (body: unknown): string => {
    const text = JSON.stringify(body);
    if (last?.body !== text) last = { body: text, key: random() };
    return last.key;
  };
}
