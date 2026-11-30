import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import i18next, { type TFunction } from "i18next";
import { beforeAll, describe, expect, it } from "vitest";

import type { BoardMsg, GameStateView } from "../protocol/types";
import { fixture } from "../testing/fixtures";
import enErrors from "../locales/en/errors.json";
import enEvents from "../locales/en/events.json";
import enHud from "../locales/en/hud.json";
import esErrors from "../locales/es/errors.json";
import esEvents from "../locales/es/events.json";
import esHud from "../locales/es/hud.json";
import zhErrors from "../locales/zh/errors.json";
import zhEvents from "../locales/zh/events.json";
import zhHud from "../locales/zh/hud.json";
import {
  bestRatio, canAfford, checkTrade, costOf, countdownShare, csrfFromCookie, errorText, formatRes, logLine,
  ownedHarbors, prettyCombo, victoryTarget, visibleScoreSeats,
} from "./model";

const here = dirname(fileURLToPath(import.meta.url));
const codes = JSON.parse(readFileSync(join(here, "../../../protocol/codes.json"), "utf8")) as {
  errors: string[]; events: string[]; reasons: Record<string, string[]>;
};
// Codes the Django consumer sends (gameplay/codes.py).
const GAMEPLAY_CODES = ["game.busy", "game.not_running", "intent.bad_cid", "intent.rate_limited", "intent.spectator",
  "message.invalid", "message.too_large", "proto.unsupported"];

const SETTINGS = {
  economy: { costs: { road: { brick: 1, lumber: 1 }, city: { grain: 2, ore: 3 } }, trade: { bank_ratio: 4 } },
  trading: { harbor_trade: true },
  setup: { bank_trade_during_setup: false },
  victory: { target: 10 },
};

function state(over: Partial<GameStateView> = {}): GameStateView {
  return {
    phase: "running", now: 0, viewer: 0, bank: { ore: 5, lumber: 19 }, buildings: [], roads: [], settlers: [],
    constructions: [], robber: null, clock_started: true, next_roll_at: null, last_roll: null, dice_history: [],
    winner: null, finished_at: null,
    players: [{ seat: 0, name: "ana", colour: "red", pieces: {}, setup: { remaining: {}, done: true, settlements_built: 2 },
      settlers: [], hand: { lumber: 8, brick: 3, grain: 2, ore: 2 } }],
    ...over,
  };
}

let t: TFunction;
let tEs: TFunction;
let tZh: TFunction;
beforeAll(async () => {
  const make = async (lng: string) => {
    const i = i18next.createInstance();
    await i.init({ lng, fallbackLng: "en", resources: {
      en: { hud: enHud, errors: enErrors, events: enEvents }, es: { hud: esHud, errors: esErrors, events: esEvents },
      zh: { hud: zhHud, errors: zhErrors, events: zhEvents },
    }, interpolation: { escapeValue: false } });
    return i.t.bind(i) as TFunction;
  };
  t = await make("en");
  tEs = await make("es");
  tZh = await make("zh");
});

describe("costs and trade", () => {
  it("reads costs and the victory target from settings", () => {
    expect(costOf(SETTINGS, "city")).toEqual({ grain: 2, ore: 3 });
    expect(costOf({}, "city")).toEqual({});
    expect(victoryTarget(SETTINGS)).toBe(10);
    expect(canAfford({ grain: 2, ore: 3 }, costOf(SETTINGS, "city"))).toBe(true);
    expect(canAfford({ grain: 2, ore: 2 }, costOf(SETTINGS, "city"))).toBe(false);
    expect(canAfford(undefined, {})).toBe(true);
  });

  it("uses the best harbor the player has built on", () => {
    const board = fixture<BoardMsg>("board.json");
    const generic = board.harbors.findIndex((h) => h.resource === null);
    const lumber = board.harbors.findIndex((h) => h.resource === "lumber");
    const s = state();
    expect(bestRatio(SETTINGS, board, s, 0, "lumber")).toBe(4);
    if (generic >= 0) {
      s.buildings = [{ kind: "settlement", seat: 0, vertex: board.harbors[generic]!.vertices[0]! }];
      expect(ownedHarbors(board, s, 0)).toEqual([generic]);
      expect(bestRatio(SETTINGS, board, s, 0, "ore")).toBe(board.harbors[generic]!.ratio);
    }
    if (lumber >= 0) {
      s.buildings.push({ kind: "settlement", seat: 0, vertex: board.harbors[lumber]!.vertices[1]! });
      expect(bestRatio(SETTINGS, board, s, 0, "lumber")).toBe(board.harbors[lumber]!.ratio);
      expect(bestRatio({ ...SETTINGS, trading: { harbor_trade: false } }, board, s, 0, "lumber")).toBe(4);
    }
    // Someone else's building does not help.
    expect(bestRatio(SETTINGS, board, state({ buildings: [{ kind: "city", seat: 1, vertex: board.harbors[0]!.vertices[0]! }] }), 0, "lumber")).toBe(4);
  });

  it("pre-checks bank trades with the engine's reasons", () => {
    const board = fixture<BoardMsg>("board.json");
    const s = state();
    expect(checkTrade(SETTINGS, board, s, 0, "lumber", "ore", 2)).toEqual({ ok: true, ratio: 4 });
    expect(checkTrade(SETTINGS, board, s, 0, "lumber", "ore", 3).reason).toBe("trade.cannot_afford");
    expect(checkTrade(SETTINGS, board, s, 0, "ore", "ore", 1).reason).toBe("trade.same_resource");
    expect(checkTrade(SETTINGS, board, state({ bank: { ore: 0 } }), 0, "lumber", "ore", 1).reason).toBe("trade.bank_empty");
    const setup = state();
    setup.players[0]!.setup.done = false;
    expect(checkTrade(SETTINGS, board, setup, 0, "lumber", "ore", 1).reason).toBe("trade.setup_forbidden");
  });
});

describe("texts", () => {
  it("translates every error code the server can send, in every language", () => {
    for (const code of [...codes.errors, ...GAMEPLAY_CODES]) {
      expect(errorText(t, code)).not.toContain(code);
      expect(errorText(tEs, code)).not.toContain(code);
      expect(errorText(tZh, code)).not.toContain(code);
      expect(errorText(tZh, code)).not.toBe(errorText(t, code));
    }
    expect(errorText(t, "made.up")).toContain("made.up");
  });

  it("translates every construction cancel reason", () => {
    for (const r of codes.reasons.construction_cancelled!) {
      expect((enEvents.reason as Record<string, string>)[r]).toBeTruthy();
      expect((esEvents.reason as Record<string, string>)[r]).toBeTruthy();
    }
  });

  it("formats resources and log lines", () => {
    const name = (s: number) => ["ana", "ben"][s]!;
    expect(formatRes(t, { ore: 1, lumber: 2 })).toBe("2 lumber, 1 ore");
    expect(formatRes(tEs, { grain: 3 })).toBe("3 de trigo");
    expect(logLine(t, { k: "dice_rolled", sum: 8 }, name, 0)!.text).toBe("Rolled 8");
    expect(logLine(t, { k: "robber_moved", from_hex: 3, to_hex: 4 }, name, 0)!.text).toBe("The raider moved");
    expect(logLine(t, { k: "robber_moved", from_hex: 3, to_hex: 3 }, name, 0)!.text).toBe("The raider stayed where it was");
    expect(logLine(tEs, { k: "robber_moved", from_hex: 3, to_hex: 3 }, name, 0)!.text).toBe("El saqueador se quedó en su sitio");
    expect(logLine(t, { k: "robber_moved", from_hex: null, to_hex: null }, name, 0)!.text).toBe("The raider moved");
    expect(logLine(t, { k: "built", seat: 1, kind: "city" }, name, 0)!.text).toBe("ben built a city");
    expect(logLine(t, { k: "built", seat: 0, kind: "road" }, name, 0)!.text).toBe("You built a road");
    expect(logLine(t, { k: "produced", roll: 6, gains: { "0": { wool: 1 }, "1": { ore: 2 } } }, name, 0)!.text).toBe("You got 1 wool");
    expect(logLine(t, { k: "produced", roll: 6, gains: { "1": { ore: 2 } } }, name, 0)).toBeNull();
    expect(logLine(t, { k: "produced", roll: 2, gains: {} }, name, 0)!.text).toBe("Nobody produced anything");
    expect(logLine(t, { k: "settlers_gathered", roll: 3, gains: { "0": { fish: 1 } }, settlers: [4] }, name, 0)!.text).toBe("Your settlers gathered 1 fish");
    expect(logLine(t, { k: "settlers_gathered", roll: 3, gains: { "1": { fish: 1 } }, settlers: [5] }, name, 0)).toBeNull();
    expect(logLine(t, { k: "construction_cancelled", seat: 1, reason: "conflict" }, name, 0)!.text)
      .toBe("ben: building stopped (someone else finished a building there or next to it first)");
    expect(logLine(t, { k: "construction_cancelled", seat: 0, reason: "conflict", refund: { brick: 1, lumber: 1 } }, name, 0)!.text)
      .toBe("Your construction stopped (someone else finished a building there or next to it first). You got back 1 lumber, 1 brick");
    expect(logLine(tEs, { k: "construction_cancelled", seat: 0, reason: "conflict", refund: { grain: 1 } }, name, 0)!.text)
      .toBe("Tu construcción se detuvo (otro jugador terminó antes un edificio ahí o al lado). Te devolvimos 1 de trigo");
    expect(logLine(t, { k: "game_over", winner: 1, points: {} }, name, 0)!.text).toBe("ben won the game");
    expect(logLine(t, { k: "game_over", winner: 0, points: {} }, name, 0)!.text).toBe("You won the game");
    const lr = (seat: number | null, previous: number | null) =>
      logLine(t, { k: "longest_road", seat, previous, lengths: { "0": 3, "1": 6 } }, name, 0);
    expect(lr(1, null)!.text).toBe("ben has the Royal Road (6 roads)");
    expect(lr(0, 1)!.text).toBe("You have the Royal Road (3 roads)");
    expect(lr(null, 1)!.text).toBe("Nobody holds the Royal Road now");
    expect(lr(1, 1)).toBeNull();
    expect(logLine(t, { k: "dev_card_bought", seat: 0, card: "knight", deck_left: 3 }, name, 0)!.text).toBe("You bought a development: Soldier");
    expect(logLine(t, { k: "dev_card_bought", seat: 1, deck_left: 3 }, name, 0)!.text).toBe("ben bought a development");
    expect(logLine(t, { k: "dev_card_played", seat: 1, card: "knight", hex: 3, victim: 0, stolen: 1 }, name, 0)!.text)
      .toBe("ben played a soldier and robbed you");
    expect(logLine(t, { k: "dev_card_played", seat: 0, card: "monopoly", resource: "ore", taken: { "1": 3 } }, name, 0)!.text)
      .toBe("You took every ore (3) with a hoard");
    expect(logLine(t, { k: "largest_army", seat: 1, previous: 0, knights: { "1": 4 } }, name, 0)!.text)
      .toBe("ben has the Biggest Militia (4 soldiers)");
    expect(logLine(t, { k: "offer_posted", seat: 1, offer: 2, give: { brick: 2 }, get: { ore: 1 } }, name, 0)!.text)
      .toBe("ben offers 2 brick for 1 ore");
    expect(logLine(t, { k: "offer_closed", seat: 1, offer: 2, reason: "accepted", by: 0, give: { brick: 2 }, get: { ore: 1 } },
      name, 0)!.text).toBe("ben traded 2 brick to you for 1 ore");
    expect(logLine(t, { k: "offer_closed", seat: 1, offer: 2, reason: "cancelled" }, name, 0)).toBeNull();
    expect(logLine(t, { k: "starting_resources", seat: 0, gained: {} }, name, 0)).toBeNull();
    expect(logLine(t, { k: "settler_step" }, name, 0)).toBeNull();
    // Every event kind either has a line or is deliberately skipped, never throws.
    for (const k of codes.events) logLine(t, { k, seat: 0, gains: {}, give: {}, get: {} }, name, 0);
  });

  it("shows keys readably", () => {
    expect(prettyCombo("Shift+KeyW")).toBe("Shift + W");
    expect(prettyCombo("ArrowUp")).toBe("↑");
    expect(prettyCombo("Digit2")).toBe("2");
    expect(prettyCombo("Equal")).toBe("=");
  });
});

describe("misc", () => {
  it("countdown share", () => {
    expect(countdownShare(20_000, 10_000, 20_000)).toBe(0.5);
    expect(countdownShare(20_000, 30_000, 20_000)).toBe(0);
    expect(countdownShare(null, 0, 20_000)).toBe(0);
  });

  it("reads the CSRF cookie", () => {
    expect(csrfFromCookie("a=1; csrftoken=abc%3D; b=2")).toBe("abc=");
    expect(csrfFromCookie("a=1")).toBe("");
  });
});

describe("score list with many players", () => {
  const players = Array.from({ length: 10 }, (_, i) => ({ seat: i, points: i === 7 ? 9 : i === 2 ? 6 : i === 5 ? 6 : 2 }));
  it("shows everyone when unfolded or when the table is small", () => {
    expect(visibleScoreSeats(players, 0, false)).toHaveLength(10);
    expect(visibleScoreSeats(players.slice(0, 6), 0, true)).toHaveLength(6);
  });
  it("folds to the three leaders and me, in seat order", () => {
    expect(visibleScoreSeats(players, 9, true)).toEqual([2, 5, 7, 9]);
    expect(visibleScoreSeats(players, 7, true)).toEqual([2, 5, 7]);
    expect(visibleScoreSeats(players, null, true)).toEqual([2, 5, 7]);
  });
});
