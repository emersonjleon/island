import { describe, expect, it } from "vitest";
import { buildButtons } from "./Hud";

describe("build buttons", () => {
  it("keeps the classic row and puts the megacity in the row below once the player has a city", () => {
    const kinds = (s: Record<string, unknown>, cities: number) => {
      const b = buildButtons(s, cities);
      return [b.main.map((x) => x.kind), b.extra.map((x) => x.kind)];
    };
    const classic = ["road", "settlement", "city"];
    expect(kinds({ pieces: { megacities: 4 } }, 0)).toEqual([classic, []]);
    expect(kinds({ pieces: { megacities: 4 } }, 1)).toEqual([classic, ["megacity"]]);
    expect(kinds({ pieces: { megacities: 0 } }, 2)).toEqual([classic, []]);
    expect(kinds({ pieces: { megacities: 4 }, navigation: { enabled: true } }, 1)).toEqual([classic, ["route", "megacity"]]);
    expect(kinds({ navigation: { enabled: false } }, 0)).toEqual([classic, []]);
    expect(kinds({ pieces: { megacities: 4, boats: 3 }, navigation: { enabled: true } }, 1)).toEqual([classic, ["route", "boat", "megacity"]]);
  });
});

describe("age locks", () => {
  it("reads the age each construction needs only when ages are on", async () => {
    const { unlockAge } = await import("../state/ages");
    const ages = { ages: { enabled: true, unlock: { road: 1, settlement: 1, city: 1, megacity: 3 } } };
    expect(unlockAge(ages, "megacity")).toBe(3);
    expect(unlockAge(ages, "city")).toBe(1);
    expect(unlockAge({ ages: { enabled: false, unlock: { megacity: 3 } } }, "megacity")).toBe(1);
    expect(unlockAge({}, "megacity")).toBe(1);
  });
});

describe("time limit", () => {
  it("counts down from the game start, only when the game has a limit", async () => {
    const { timeLimitLeft } = await import("./Hud");
    expect(timeLimitLeft({ victory: { time_limit_ms: 600_000 } }, 120_000)).toBe(480_000);
    expect(timeLimitLeft({ victory: { time_limit_ms: 600_000 } }, 700_000)).toBe(0);
    expect(timeLimitLeft({ victory: { time_limit_ms: null } }, 1)).toBeNull();
    expect(timeLimitLeft({}, 1)).toBeNull();
  });
});
