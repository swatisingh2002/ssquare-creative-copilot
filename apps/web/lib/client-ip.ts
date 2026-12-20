/**
 * The X-Forwarded-For entry appended by the `hops`-th trusted proxy, counted from the right. Entries to the left
 * of it were written by the caller and can be forged, so they are never used. Returns null when hops is 0 or the
 * header has too few entries.
 */
export function clientIp(forwardedFor: string | null, hops: number): string | null {
  const parts = (forwardedFor ?? "").split(",").map((p) => p.trim()).filter(Boolean);
  return hops > 0 && parts.length >= hops ? (parts.at(-hops) ?? null) : null;
}
