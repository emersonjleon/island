import { describe, expect, it } from "vitest";
import { scoringLines, variantHelpKeys } from "./Guide";

describe("variantHelpKeys", () => {
  it("lists nothing for the classic game", () => {
    expect(variantHelpKeys({ ages: { enabled: false }, settlers: { leave_after_setup: true }, visibility: { map: "open", hidden_numbers: false } })).toEqual([]);
  });
  it("explains settlers in every game where they stay", () => {
    expect(variantHelpKeys({ ages: { enabled: true }, settlers: { leave_after_setup: true } })).toEqual(["ages"]);
    expect(variantHelpKeys({ ages: { enabled: true }, settlers: { leave_after_setup: false } })).toEqual(["ages", "settlers"]);
    expect(variantHelpKeys({ settlers: { leave_after_setup: false } })).toEqual(["settlers"]);
  });
  it("explains the fog and hidden numbers", () => {
    expect(variantHelpKeys({ visibility: { map: "explored", hidden_numbers: true } })).toEqual(["fog", "numbers"]);
  });

  it("explains the party, extra or shared", () => {
    expect(variantHelpKeys({ party: { enabled: true, loot: "extra" } })).toEqual(["party"]);
    expect(variantHelpKeys({ party: { enabled: true, loot: "shared" }, settlers: { leave_after_setup: false } }))
      .toEqual(["settlers", "party_shared"]);
    expect(variantHelpKeys({ party: { enabled: false } })).toEqual([]);
  });

  it("adds sailing and island dominion for the islands preset", () => {
    expect(variantHelpKeys({ ages: { enabled: true }, navigation: { enabled: true }, board: { islands: { layout: "mother", dominion_points: 1 } } }))
      .toEqual(["ages", "sailing_ages", "dominion"]);
    expect(variantHelpKeys({ navigation: { enabled: true } })).toEqual(["sailing"]);
  });
});

const classicDecks = { deck: { knight: 14, victory_point: 5, road_building: 2 } };
const keys = (settings: Record<string, unknown>) => scoringLines(settings).map((l) => l.key);

describe("scoringLines", () => {
  it("lists buildings, awards and monuments for the classic game", () => {
    expect(keys({ dev_cards: classicDecks, pieces: { megacities: 0 } })).toEqual(["settlement", "city", "longest_road", "largest_army", "victory_point"]);
  });
  it("takes the points and minimums from the settings", () => {
    const lines = scoringLines({ dev_cards: classicDecks, pieces: { megacities: 4 },
      victory: { building_points: { settlement: 1, city: 3, megacity: 5 }, longest_road: { points: 3, min: 6 } } });
    expect(lines.find((l) => l.key === "city")?.params).toEqual({ count: 3 });
    expect(lines.find((l) => l.key === "megacity")?.params).toMatchObject({ count: 5 });
    expect(lines.find((l) => l.key === "longest_road")?.params).toEqual({ count: 3, min: 6 });
  });
  it("leaves out sources worth nothing and cards not in the deck", () => {
    expect(keys({ dev_cards: { deck: { road_building: 2 } }, pieces: { megacities: 0 }, victory: { longest_road: { points: 0 } } }))
      .toEqual(["settlement", "city"]);
  });
  it("adds the ages, the megacity's age, settlers and islands", () => {
    const settings = {
      ages: { enabled: true, unlock: { megacity: 3 }, age2: { bonus: { points: 1 } }, age3: { bonus: { points: 2 } } },
      dev_cards: { deck: { knight: 14 }, tier1_vp_cards: 0, deck_tier3: { victory_point: 5 } },
      pieces: { megacities: 4 }, settlers: { leave_after_setup: false, largest_population: { points: 2, min: 3 } },
      board: { islands: { layout: "mother", dominion_points: 1 } },
    };
    expect(keys(settings)).toEqual(["settlement", "city", "megacity_age", "longest_road", "largest_army", "victory_point",
      "largest_population", "dominion", "age2", "age3"]);
    expect(scoringLines(settings).find((l) => l.key === "megacity_age")?.params).toMatchObject({ age: "III" });
  });
});
