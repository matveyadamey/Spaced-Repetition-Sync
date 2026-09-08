/** Normalize user-entered deck name from the create-deck modal. */
export function normalizeDeckName(raw: string | null | undefined): string | null {
  if (raw == null) {
    return null;
  }
  const cleaned = raw.trim().replace(/\s+/g, " ");
  return cleaned.length > 0 ? cleaned : null;
}
