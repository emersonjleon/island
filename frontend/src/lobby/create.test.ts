import { describe, expect, it } from "vitest";

import { customValues, formatStat, keepText, presetValues, savesOnEnter, type PresetsData } from "./create";

const data: PresetsData = {
  presets: {
    classic: { players: 4, values: { "4": { land_hexes: 19, target: 10, robber: true } } },
    custom: { players: 4, values: { "4": { land_hexes: 19, target: 10, robber: true } } },
  },
  stats: [],
  custom: "custom",
};

describe("create-game form", () => {
  it("uses typed values in a custom game and falls back to the base", () => {
    const typed: Record<string, boolean | string> = { land_hexes: " 30 ", target: "", robber: false };
    const base = { land_hexes: 19, target: 10, robber: true };
    expect(customValues(base, (n) => typed[n])).toEqual({
      land_hexes: 30, target: 10, robber: false,
    });
    expect(customValues({ target: 10 }, () => "abc")).toEqual({ target: 10 });
  });

  it("ignores the fields for other game types", () => {
    expect(presetValues(data, "classic", 4, () => "99")).toEqual({ land_hexes: 19, target: 10, robber: true });
    expect(presetValues(data, "custom", 4, () => "12")?.target).toBe(12);
    expect(presetValues(data, "classic", 7, () => undefined)).toBeNull();
  });

  it("starts a custom game from the type chosen before it", () => {
    const withBlitz: PresetsData = {
      ...data,
      presets: { ...data.presets, blitz: { players: 4, values: { "4": { land_hexes: 19, target: 7, robber: true } } } },
    };
    expect(presetValues(withBlitz, "custom", 4, () => "", "blitz")?.target).toBe(7);
    expect(presetValues(withBlitz, "custom", 4, () => "", "classic")?.target).toBe(10);
    expect(presetValues(withBlitz, "blitz", 4, () => "12", "classic")?.target).toBe(7);
  });

  it("formats summary lines", () => {
    expect(formatStat({ a: 15, b: 5, c: 4 }, ["a", "b", "c"], "Yes", "No")).toBe("15 / 5 / 4");
    expect(formatStat({ robber: false }, ["robber"], "Sí", "No")).toBe("No");
  });

  it("names the base type's choice in the keep option", () => {
    const options = [{ value: "", text: "–" }, { value: "1", text: "Yes" }, { value: "0", text: "No" }];
    expect(keepText(options, "0")).toBe("(No)");
    expect(keepText(options, undefined)).toBe("–");
  });
});

describe("savesOnEnter", () => {
  it("saves only from the name box", () => {
    expect(savesOnEnter("Enter", "save_name")).toBe(true);
    expect(savesOnEnter("Enter", "target")).toBe(false);
    expect(savesOnEnter("a", "save_name")).toBe(false);
  });
});

describe("maps in a custom game", () => {
  const withMaps: PresetsData = {
    presets: {
      classic: { players: 4, values: { "4": { land_hexes: 19, main_hexes: 19, islets: 0, navigation: false } } },
    },
    stats: [],
    custom: "custom",
    maps: {
      single: { label: "One island", islets: 0, islet_hexes: 0, navigation: false },
      mother: { label: "Mother", islets: 4, islet_hexes: 16, navigation: true },
      archipelago: { label: "Archipelago", islets: 0, islands: 5, islet_hexes: 26, navigation: true },
    },
    fields: { navigation: "s:navigation.enabled" },
  };

  it("adds the islets of the chosen map and turns sea routes on", () => {
    const read = (n: string) => ({ map: "mother", land_hexes: "" } as Record<string, string>)[n];
    expect(presetValues(withMaps, "custom", 4, read)).toEqual(
      { land_hexes: 35, main_hexes: 19, islets: 4, archipelago: 0, navigation: true });
  });

  it("shows the archipelago's islands and its land", () => {
    const read = (n: string) => ({ map: "archipelago", land_hexes: "" } as Record<string, string>)[n];
    expect(presetValues(withMaps, "custom", 4, read)).toEqual(
      { land_hexes: 45, main_hexes: 19, islets: 0, archipelago: 5, navigation: true });
  });

  it("keeps a typed island size and the base type's own map", () => {
    const typed = (n: string) => ({ map: "mother", land_hexes: "40" } as Record<string, string>)[n];
    expect(presetValues(withMaps, "custom", 4, typed)?.land_hexes).toBe(40);
    const same = (n: string) => ({ map: "single" } as Record<string, string>)[n];
    expect(presetValues(withMaps, "custom", 4, same)?.land_hexes).toBe(19);
  });

  it("reads yes/no settings from their select", () => {
    const read = (n: string) => ({ "s:navigation.enabled": "1" } as Record<string, string>)[n];
    expect(presetValues(withMaps, "custom", 4, read)?.navigation).toBe(true);
  });
});
