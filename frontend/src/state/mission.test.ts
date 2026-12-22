import { describe, expect, it } from "vitest";

import enHud from "../locales/en/hud.json";
import esHud from "../locales/es/hud.json";
import zhHud from "../locales/zh/hud.json";
import { missionOf, missionTargets, scoreMatters, type MissionView } from "./mission";

const step = (id: string, over = {}) => ({ id, kind: "reach", need: 1, have: 0, done: false, active: false, at: [], ...over });
const mission: MissionView = {
  id: "c1m1", seat: 0, result: null, stars: 0, star_ms: [1, 2],
  objectives: [step("a", { done: true, at: [1] }), step("b", { active: true, at: [4, 5] }), step("c", { at: [9] })],
};

describe("story mission", () => {
  it("is absent in ordinary games", () => {
    expect(missionOf({ mission: {} })).toBeNull();
    expect(missionOf({})).toBeNull();
    expect(missionTargets(null)).toEqual([]);
  });

  it("marks only the places of the current objective", () => {
    expect(missionOf({ mission })).toBe(mission);
    expect(missionTargets({ mission })).toEqual([4, 5]);
  });

  it("shows a points target only where points decide", () => {
    expect(scoreMatters({})).toBe(true);
    expect(scoreMatters({ mission })).toBe(false);
    expect(scoreMatters({ mission: { ...mission, objectives: [step("p", { kind: "points" })] } })).toBe(true);
  });

  it("has its texts in every language", () => {
    const keys = Object.keys(enHud.story).sort();
    for (const hud of [esHud, zhHud]) expect(Object.keys(hud.story).sort()).toEqual(keys);
  });
});
