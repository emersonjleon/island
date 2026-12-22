import { describe, expect, it } from "vitest";

import type { GameStateView } from "../protocol/types";
import en from "../locales/en/hud.json";
import { guideStep, TIP_ROLLS } from "./guide";
import { warHelpKeys } from "./war";

describe("war help", () => {
  it("lists only the rules this game plays, all of them written", () => {
    expect(warHelpKeys({})).toEqual([]);
    const raid = warHelpKeys({ conflict: { mode: "raid" } });
    expect(raid).toContain("noSiege");
    expect(raid).not.toContain("siege");
    const war = warHelpKeys({ conflict: { mode: "war" }, ages: { enabled: true } });
    expect(war).toEqual(expect.arrayContaining(["age", "siege", "wall"]));
    const how = en.war.how as Record<string, { title: string; text: string }>;
    for (const k of [...raid, ...war]) expect(how[k]?.text, k).toBeTruthy();
  });

  it("gives a war tip every other time, for what the player can do now", () => {
    const state = (rolls: number, soldiers: number, targets = {}) => ({
      phase: "running", clock_started: true, dice_history: new Array(rolls).fill(8), constructions: [], buildings: [],
      players: [{ seat: 0, setup: { remaining: {}, done: true } }], conflict: { targets },
      settlers: Array.from({ length: soldiers }, (_, id) => ({ id, seat: 0, soldier: true, path: [], step: null })),
    }) as unknown as GameStateView;
    const war = { conflict: { mode: "war" } };
    const tip = (s: GameStateView, settings: Record<string, unknown>) => (guideStep(s, 0, settings) as { tip: string }).tip;
    expect(tip(state(0, 0), war)).toBe("produce");
    expect(tip(state(TIP_ROLLS, 0), war)).toBe("war_train");
    expect(tip(state(TIP_ROLLS, 0), { ...war, ages: { enabled: true } })).toBe("war_wait");
    expect(tip(state(TIP_ROLLS, 1), war)).toBe("war_attack");
    expect(tip(state(TIP_ROLLS, 1, { "0": { kind: "road", target: 1 } }), war)).toBe("war_busy");
    expect(tip(state(2 * TIP_ROLLS, 0), war)).toBe("roads");
    expect(tip(state(TIP_ROLLS, 0), {})).toBe("roads");
  });
});
