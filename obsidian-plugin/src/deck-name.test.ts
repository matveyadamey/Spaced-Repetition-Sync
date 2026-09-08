import { describe, expect, it } from "vitest";

import { normalizeDeckName } from "./deck-name";

describe("normalizeDeckName", () => {
  it("returns null for empty or whitespace", () => {
    expect(normalizeDeckName(null)).toBeNull();
    expect(normalizeDeckName(undefined)).toBeNull();
    expect(normalizeDeckName("")).toBeNull();
    expect(normalizeDeckName("   ")).toBeNull();
  });

  it("trims and collapses inner spaces", () => {
    expect(normalizeDeckName("  Матан  ")).toBe("Матан");
    expect(normalizeDeckName("Линейная   алгебра")).toBe("Линейная алгебра");
  });
});
