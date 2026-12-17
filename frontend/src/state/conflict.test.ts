import { describe, expect, it } from "vitest";

import { buildingLife, conflictLife, lifeKey, siegeOn, warOn } from "./conflict";

describe("war settings", () => {
  it("reads the numbers and falls back to the defaults", () => {
    expect(warOn({})).toBe(false);
    expect(warOn({ conflict: { mode: "raid" } })).toBe(true);
    expect(conflictLife({ conflict: { soldier_life: 80 } }).soldier).toBe(80);
    expect(conflictLife({}).road).toBe(50);
  });
});

describe("sieges", () => {
  it("knows building life, walls and keys", () => {
    expect(siegeOn({ conflict: { mode: "raid" } })).toBe(false);
    expect(siegeOn({ conflict: { mode: "war" } })).toBe(true);
    const life = conflictLife({});
    expect(buildingLife(life, "city", false)).toBe(200);
    expect(buildingLife(life, "megacity", true)).toBe(450);
    expect(lifeKey("settlement", 4)).toBe("bld:4");
    expect(lifeKey("road", 4)).toBe("road:4");
  });
});
