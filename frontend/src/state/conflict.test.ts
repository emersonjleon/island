import { describe, expect, it } from "vitest";

import type { GameStateView } from "../protocol/types";
import { attackable, attacksOn, buildingLife, canAttack, conflictLife, lifeKey, siegeBlock, siegeOn, trainBlock, warOn } from "./conflict";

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

describe("who may attack whom", () => {
  const settings = { conflict: { mode: "war" }, ages: { enabled: true } };
  const state = (ages: number[]) => ({
    players: ages.map((_, seat) => ({ seat, points: 5 - seat, setup: { done: true }, pieces: { settlement: 2 } })),
    ages: { players: Object.fromEntries(ages.map((age, i) => [String(i), { age, advancing: null, reached: {} }])) },
    buildings: [{ kind: "settlement", seat: 1, vertex: 4 }, { kind: "city", seat: 1, vertex: 9 }],
    settlers: [], constructions: [],
  }) as unknown as GameStateView;

  it("needs the Golden Age, and spares the first age", () => {
    expect(canAttack(settings, state([2, 2]), 0)).toBe(false);
    expect(trainBlock(settings, state([2, 2]), 0)).toEqual({ code: "conflict.too_early", params: { age: 3 } });
    expect(attackable(settings, state([3, 1]), 0, 1)).toBe(false);
    expect(attackable(settings, state([3, 2]), 0, 1)).toBe(true);
    expect(attackable({ ...settings, conflict: { mode: "war", attack_up_only: true } }, state([3, 2]), 0, 1)).toBe(false);
    expect(trainBlock(settings, state([3, 2]), 0)!.code).toBe("conflict.need_city");
  });

  it("knows which buildings cannot be besieged now", () => {
    const s = state([3, 2]);
    expect(siegeBlock(settings, s, 4, 0)?.code).toBe("conflict.protected");
    expect(siegeBlock(settings, s, 9, 0)).toBeNull();
    s.conflict = { truce: { "9": 100 } };
    expect(siegeBlock(settings, s, 9, 50)?.code).toBe("conflict.truce");
  });

  it("lists the attacks on a player until a while after they arrive", () => {
    const s = state([3, 2]);
    s.conflict = { warnings: [{ by: 0, seat: 1, kind: "siege", target: 9, arrive: 100 }, { by: 0, seat: 0, kind: "road", target: 1, arrive: 50 }] };
    expect(attacksOn(s, 1, 120, 50).map((a) => a.target)).toEqual([9]);
    expect(attacksOn(s, 1, 151, 50)).toEqual([]);
  });
});
