import { describe, expect, it } from "vitest";

import { conflictLife, warOn } from "./conflict";

describe("war settings", () => {
  it("reads the numbers and falls back to the defaults", () => {
    expect(warOn({})).toBe(false);
    expect(warOn({ conflict: { mode: "raid" } })).toBe(true);
    expect(conflictLife({ conflict: { soldier_life: 80 } }).soldier).toBe(80);
    expect(conflictLife({}).road).toBe(50);
  });
});
