import { describe, expect, it } from "vitest";

import type { BoardMsg, EventsMsg, GameStateView, StateMsg } from "../protocol/types";
import { fixture } from "../testing/fixtures";
import { GameStore, applyEvent, known } from "./store";

function baseState(): GameStateView {
  return {
    phase: "setup", now: 0, viewer: 0, bank: {}, buildings: [], roads: [], settlers: [], constructions: [],
    robber: 9, clock_started: false, next_roll_at: null, last_roll: null, dice_history: [], winner: null,
    finished_at: null,
    players: [0, 1].map((seat) => ({ seat, name: `p${seat}`, colour: seat ? "blue" : "red", pieces: {},
      setup: { remaining: {}, done: false, settlements_built: 0 }, settlers: [] })),
  };
}

describe("placing the robber after a 7", () => {
  it("tracks who chooses until it is placed or the time runs out", () => {
    const s = baseState();
    applyEvent(s, { k: "robber_choice", at: 1000, seat: 1, until: 21000 });
    expect(s.robber_choice).toEqual({ seat: 1, until: 21000 });
    applyEvent(s, { k: "robber_moved", at: 5000, from_hex: 9, to_hex: 4 });   // a knight meanwhile
    expect(s.robber_choice).toEqual({ seat: 1, until: 21000 });
    applyEvent(s, { k: "robber_moved", at: 21000, from_hex: 4, to_hex: 5 });
    expect(s.robber_choice).toEqual({});
    applyEvent(s, { k: "robber_choice", at: 30000, seat: 0, until: 50000 });
    applyEvent(s, { k: "robber_placed", at: 31000, seat: 0, victim: null, stolen: 0 });
    expect(s.robber_choice).toEqual({});
  });
});

describe("the creator's pause", () => {
  it("follows game_paused and game_resumed", () => {
    const s = baseState();
    s.pause = { paused: false, by: null, at: null, limit_ms: null, host: 0 };
    applyEvent(s, { k: "game_paused", at: 4000, seat: 0, limit_ms: 120000 });
    expect(s.pause).toEqual({ paused: true, by: 0, at: 4000, limit_ms: 120000, host: 0 });
    applyEvent(s, { k: "game_resumed", at: 4000, seat: 0, reason: "time" });
    expect(s.pause).toEqual({ paused: false, by: null, at: null, limit_ms: null, host: 0 });
  });
});

describe("party piles", () => {
  it("follow party_cards, party_taken and party_gone", () => {
    const s = baseState();
    applyEvent(s, { k: "party_cards", at: 1000, token: 4, hex: 2, resource: "ore", cards: 2, stake: { "1": 1 }, expires_at: 6000 });
    expect(s.party?.piles?.["4"]).toEqual({ hex: 2, resource: "ore", cards: 2, stake: { "1": 1 }, expires_at: 6000 });
    applyEvent(s, { k: "party_taken", at: 1200, token: 4, seat: 0, resource: "ore", cards: 1, left: 1 });
    expect(s.party?.piles?.["4"]?.cards).toBe(1);
    applyEvent(s, { k: "party_taken", at: 1400, token: 4, seat: 2, resource: "ore", cards: 1, left: 0 });
    expect(s.party?.piles?.["4"]).toBeUndefined();
    applyEvent(s, { k: "party_cards", at: 2000, token: 5, hex: 3, resource: "wool", cards: 1, stake: {}, expires_at: 7000 });
    applyEvent(s, { k: "party_gone", at: 7000, token: 5, cards: 1 });
    expect(s.party?.piles).toEqual({});
  });
});

describe("GameStore contract with the Python fixtures", () => {
  it("loads board and state fixtures", () => {
    const store = new GameStore();
    expect(store.apply(fixture<BoardMsg>("board.json"))).toBe("ok");
    expect(store.apply({ ...fixture<StateMsg>("state_seat0.json"), t: "state" })).toBe("ok");
    expect(store.board!.hexes.length).toBeGreaterThan(19);
    expect(store.state!.players[0]!.hand).toBeDefined();
    expect(store.state!.players[1]!.hand).toBeUndefined();
  });

  it("applies every fixture event kind without throwing", () => {
    for (const name of ["events_seat0.json", "events_seat1.json", "events_spectator.json"]) {
      const msg = fixture<EventsMsg>(name);
      const state = baseState();
      for (const ev of msg.events) applyEvent(state, ev);
      expect(state.phase).toBe("finished");
      expect(state.winner).toBe(0);
    }
  });
});

describe("GameStore reducers", () => {
  function storeWithState(): GameStore {
    const store = new GameStore();
    store.apply({ t: "state", seq: 3, now: 0, state: baseState() });
    return store;
  }

  it("detects gaps and ignores old batches", () => {
    const store = storeWithState();
    expect(store.apply({ t: "events", seq: 3, now: 1, events: [] })).toBe("ignored");
    expect(store.apply({ t: "events", seq: 5, now: 1, events: [] })).toBe("gap");
    expect(store.apply({ t: "events", seq: 4, now: 1, events: [] })).toBe("ok");
    expect(store.seq).toBe(4);
  });

  it("walks a settler, builds and scores", () => {
    const store = storeWithState();
    store.apply({ t: "events", seq: 4, now: 10, events: [
      { k: "settler_landed", settler: 1, seat: 0, vertex: 5 },
      { k: "settler_step", settler: 1, edge: 7, from_v: 5, to_v: 6, t0: 0, t1: 1500 },
      { k: "settler_path", settler: 1, path: [8] },
    ] });
    const s = store.state!;
    expect(s.settlers[0]!.step!.to_v).toBe(6);
    expect(s.players[0]!.settlers).toEqual([1]);
    store.apply({ t: "events", seq: 5, now: 1500, events: [
      { k: "settler_arrived", settler: 1, vertex: 6 },
      { k: "construction_started", id: 3, seat: 0, kind: "settlement", target: 6, builder: 1, t0: 1500, t1: 9500, paid: {} },
    ] });
    expect(s.settlers[0]!.vertex).toBe(6);
    expect(s.constructions).toHaveLength(1);
    store.apply({ t: "events", seq: 6, now: 9500, events: [
      { k: "built", seat: 0, kind: "settlement", target: 6, points_after: 1 },
      { k: "built", seat: 0, kind: "road", target: 7, points_after: 1 },
      { k: "settler_left", settler: 1, seat: 0 },
    ] });
    expect(s.constructions).toHaveLength(0);
    expect(s.buildings).toEqual([{ kind: "settlement", seat: 0, vertex: 6 }]);
    expect(s.roads).toEqual([{ edge: 7, seat: 0 }]);
    expect(s.settlers).toHaveLength(0);
    expect(s.players[0]!.points).toBe(1);
  });

  it("upgrades a settlement in place and tracks the dice clock", () => {
    const store = storeWithState();
    const s = store.state!;
    s.buildings = [{ kind: "settlement", seat: 1, vertex: 4 }];
    store.apply({ t: "events", seq: 4, now: 0, events: [
      { k: "clock_started", next_roll_at: 20000 },
      { k: "dice_rolled", dice: [3, 4], sum: 7, next_roll_at: 40000 },
      { k: "robber_moved", from_hex: 9, to_hex: 2 },
      { k: "built", seat: 1, kind: "city", target: 4, points_after: 2 },
      { k: "hand", seat: 1, hand_count: 3 },
    ] });
    expect(s.phase).toBe("running");
    expect(s.buildings).toEqual([{ kind: "city", seat: 1, vertex: 4 }]);
    expect(s.dice_history).toEqual([7]);
    expect(s.next_roll_at).toBe(40000);
    expect(s.robber).toBe(2);
    expect(s.players[1]!.hand_count).toBe(3);
  });

  it("keeps buildable only for the viewer", () => {
    const store = storeWithState();
    store.apply({ t: "events", seq: 4, now: 0, events: [
      { k: "buildable", seat: 1, roads: [1], settlements: [], cities: [] },
    ] });
    expect(store.state!.buildable).toBeUndefined();
    store.apply({ t: "events", seq: 5, now: 0, events: [
      { k: "buildable", seat: 0, roads: [1], settlements: [2], cities: [] },
    ] });
    expect(store.state!.buildable!.settlements).toEqual([2]);
  });

  it("counts down setup slots as setup pieces are built", () => {
    const state = baseState();
    state.players[0]!.setup = { remaining: { settlement: 2, road: 2 }, done: false, settlements_built: 0 };
    applyEvent(state, { k: "built", seat: 0, kind: "settlement", target: 5, points_after: 1 });
    applyEvent(state, { k: "built", seat: 0, kind: "road", target: 9, points_after: 1 });
    expect(state.players[0]!.setup).toEqual({ remaining: { settlement: 1, road: 1 }, done: false, settlements_built: 1 });
    applyEvent(state, { k: "setup_complete", seat: 0 });
    applyEvent(state, { k: "built", seat: 0, kind: "road", target: 10, points_after: 1 });
    expect(state.players[0]!.setup.remaining.road).toBe(1);
  });

  it("tracks development cards, plays and the Largest Army", () => {
    const state = baseState();
    state.dice_history = [8];
    applyEvent(state, { k: "dev_card_bought", at: 100, seat: 0, card: "knight", deck_left: 24 });
    applyEvent(state, { k: "dev_card_bought", at: 120, seat: 1, deck_left: 23 });
    expect(state.dev_cards!.players["0"]!.cards).toEqual([{ kind: "knight", at: 100, roll: 1 }]);
    expect(state.dev_cards!.players["1"]!.count).toBe(1);
    expect(state.dev_cards!.deck_left).toBe(23);
    state.dice_history = [8, 6];
    applyEvent(state, { k: "dev_card_played", at: 300, seat: 0, card: "knight", hex: 4, victim: 1, stolen: 1 });
    expect(state.dev_cards!.players["0"]!.cards).toEqual([]);
    expect(state.dev_cards!.players["0"]!.last_play).toEqual({ at: 300, roll: 2 });
    applyEvent(state, { k: "largest_army", seat: 0, previous: null, knights: { "0": 3, "1": 0 } });
    expect(state.dev_cards!.army).toBe(0);
    expect(state.dev_cards!.players["0"]!.knights).toBe(3);
    applyEvent(state, { k: "dev_card_played", at: 400, seat: 0, card: "road_building", roads: 2 });
    expect(state.dev_cards!.players["0"]!.free_roads).toBe(2);
    applyEvent(state, { k: "construction_started", id: 1, seat: 0, kind: "road", target: 3, builder: null, t0: 0, t1: 1, paid: {} });
    expect(state.dev_cards!.players["0"]!.free_roads).toBe(1);
  });

  it("tracks the Longest Road holder and lengths", () => {
    const state = baseState();
    applyEvent(state, { k: "longest_road", seat: 1, previous: null, lengths: { "0": 2, "1": 5 } });
    expect(state.longest_road).toEqual({ holder: 1, lengths: { "0": 2, "1": 5 } });
    applyEvent(state, { k: "longest_road", seat: null, previous: 1, lengths: { "0": 2, "1": 3 } });
    expect(state.longest_road!.holder).toBeNull();
  });
});

describe("Growing sight", () => {
  it("keeps a partial board by id and grows it with revealed land and numbers", () => {
    const store = new GameStore();
    const fog = fixture<BoardMsg>("board_seat0_fog.json");
    store.apply(fog);
    const board = store.board!;
    expect(board.partial).toBe(true);
    for (const h of known(board.hexes)) expect(board.hexes[h.id]).toBe(h);
    const before = known(board.hexes).length;
    store.apply({ t: "state", seq: 1, now: 0, state: baseState() });
    const hex = { id: 500, q: 40, r: 40, terrain: "forest" as const, token: null, land: true };
    const vertex = { id: 900, q: 40, r: 40, c: "N" as const, hexes: [500], adj_v: [], adj_e: [] };
    const building = { kind: "settlement" as const, seat: 1, vertex: 900 };
    store.apply({ t: "events", seq: 2, now: 5, events: [
      { k: "revealed", at: 5, seat: 0,
        board: { hexes: [hex], vertices: [vertex], edges: [], fishing: [], harbors: [] },
        pieces: { buildings: [building], roads: [], settlers: [], constructions: [], robber: 500 } },
      { k: "numbers_revealed", at: 5, tokens: { "500": 9 } },
    ] });
    expect(store.board).not.toBe(board);
    expect(known(store.board!.hexes).length).toBe(before + 1);
    expect(store.board!.hexes[500]!.token).toBe(9);
    expect(store.board!.vertices[900]).toEqual(vertex);
    expect(store.state!.buildings).toContainEqual(building);
    expect(store.state!.robber).toBe(500);
    store.apply({ t: "events", seq: 3, now: 6, events: [{ k: "robber_moved", at: 6, from_hex: 500, to_hex: null }] });
    expect(store.state!.robber).toBeNull();
  });

  for (const map of ["growing", "explored", "live_fog"] as const)
  it(`drops others' settlers, constructions and the robber out of sight (${map})`, () => {
    const store = new GameStore();
    store.apply(fixture<BoardMsg>("board_seat0_fog.json"));
    const state = baseState();
    store.apply({ t: "state", seq: 1, now: 0, state });
    const board = store.board!;
    const [a, b] = known(board.vertices).slice(0, 2) as [NonNullable<(typeof board.vertices)[number]>, NonNullable<(typeof board.vertices)[number]>];
    const s = store.state!;
    s.visibility = { map, hidden_numbers: false, in_sight: [] };
    s.settlers = [{ id: 1, seat: 1, vertex: a.id, path: [], step: null }, { id: 2, seat: s.viewer!, vertex: b.id, path: [], step: null }];
    s.buildings = [{ kind: "settlement", seat: 1, vertex: a.id }];
    s.robber = a.hexes[0]!;
    store.apply({ t: "events", seq: 2, now: 5, events: [{ k: "sight", at: 5, seat: s.viewer!, in_sight: [] }] });
    expect(store.state!.settlers.map((x) => x.id)).toEqual([2]);
    expect(store.state!.buildings).toHaveLength(map === "live_fog" ? 0 : 1);   // remembered, except under Live fog
    expect(store.state!.robber).toBeNull();
    expect(store.state!.visibility!.in_sight).toEqual([]);
  });

  it("keeps everything on an open map", () => {
    const store = new GameStore();
    store.apply(fixture<BoardMsg>("board_seat0_fog.json"));
    store.apply({ t: "state", seq: 1, now: 0, state: baseState() });
    const board = store.board!;
    const a = known(board.vertices)[0]!;
    const s = store.state!;
    s.visibility = { map: "open", hidden_numbers: false, in_sight: [1, 2] };
    s.settlers = [{ id: 1, seat: 1, vertex: a.id, path: [], step: null }];
    s.robber = a.hexes[0]!;
    store.apply({ t: "events", seq: 2, now: 5, events: [{ k: "sight", at: 5, seat: s.viewer!, in_sight: [3] }] });
    expect(store.state!.settlers.map((x) => x.id)).toEqual([1]);
    expect(store.state!.robber).toBe(a.hexes[0]);
  });

  it("lifts the fog when the game ends", () => {
    const store = new GameStore();
    store.apply(fixture<BoardMsg>("board_seat0_fog.json"));
    store.apply({ t: "state", seq: 1, now: 0, state: baseState() });
    expect(store.board!.partial).toBe(true);
    store.apply({ t: "events", seq: 2, now: 5, events: [{ k: "game_over", at: 5, winner: 0, points: {} }] });
    expect(store.board!.partial).toBe(false);
  });
});

describe("sea routes and island dominion", () => {
  it("builds a route, mirrors buildable routes and follows the island holders", () => {
    const s = baseState();
    applyEvent(s, { k: "built", seat: 0, kind: "route", target: 40, points_after: 0 });
    expect(s.routes).toEqual([{ edge: 40, seat: 0 }]);
    expect(s.roads).toEqual([]);
    applyEvent(s, { k: "buildable", seat: 0, roads: [], settlements: [], cities: [], megacities: [], routes: [41, 42] });
    expect(s.buildable!.routes).toEqual([41, 42]);
    applyEvent(s, { k: "island_dominion", island: 2, seat: 1, previous: null });
    applyEvent(s, { k: "island_dominion", island: 3, seat: 0, previous: null });
    expect(s.dominion).toEqual({ holders: { "2": 1, "3": 0 } });
    applyEvent(s, { k: "island_dominion", island: 2, seat: null, previous: 1 });
    expect(s.dominion).toEqual({ holders: { "3": 0 } });
  });

  it("counts held islands in the points breakdown", async () => {
    const { pointsBreakdown } = await import("./stats");
    const s = baseState();
    s.players[0]!.points = 2;
    s.dominion = { holders: { "1": 0, "2": 0, "3": 1 } };
    expect(pointsBreakdown({ board: { islands: { dominion_points: 1 } } }, s, 0))
      .toEqual([{ source: "dominion", count: 2, points: 2 }]);
  });
});

describe("war ground work", () => {
  it("takes pieces off the board and lowers buildings", () => {
    const s = baseState();
    s.buildings = [{ kind: "city", seat: 1, vertex: 4 }, { kind: "settlement", seat: 1, vertex: 8 }];
    s.roads = [{ edge: 3, seat: 1 }];
    applyEvent(s, { k: "piece_removed", at: 10, seat: 1, kind: "city", target: 4, now_kind: "settlement", reason: "siege", points_after: 2 });
    applyEvent(s, { k: "piece_removed", at: 10, seat: 1, kind: "settlement", target: 8, now_kind: null, reason: "siege", points_after: 1 });
    applyEvent(s, { k: "piece_removed", at: 10, seat: 1, kind: "road", target: 3, now_kind: null, reason: "raid", points_after: 1 });
    expect(s.buildings).toEqual([{ kind: "settlement", seat: 1, vertex: 4 }]);
    expect(s.roads).toEqual([]);
    expect(s.players[1]!.points).toBe(1);
  });

  it("follows shelters and the guarded hexes", () => {
    const s = baseState();
    s.settlers = [{ id: 1, seat: 0, vertex: 4, path: [], step: null }];
    applyEvent(s, { k: "settler_sheltered", settler: 1, seat: 0, vertex: 4, inside: true });
    expect(s.settlers[0]!.sheltered).toBe(true);
    applyEvent(s, { k: "settler_sheltered", settler: 1, seat: 0, vertex: 4, inside: false });
    expect(s.settlers[0]!.sheltered).toBe(false);
    applyEvent(s, { k: "guard", hexes: [2, 5] });
    expect(s.guard).toEqual({ hexes: [2, 5] });
  });
});

describe("raid", () => {
  it("follows training, orders, blows and falls", () => {
    const s = baseState();
    s.settlers = [{ id: 1, seat: 0, vertex: 4, path: [], step: null }, { id: 2, seat: 1, vertex: 5, path: [], step: null }];
    applyEvent(s, { k: "soldier_training", settler: 1, seat: 0, soldier: true, done_ms: 10000 });
    expect(s.conflict!.training!["1"]).toEqual({ done: 10000, soldier: true });
    applyEvent(s, { k: "soldier_ready", settler: 1, seat: 0, soldier: true, cancelled: false });
    expect(s.settlers[0]!.soldier).toBe(true);
    expect(s.conflict!.training).toEqual({});
    applyEvent(s, { k: "soldier_orders", seat: 0, soldiers: [1], kind: "road", target: 7 });
    expect(s.conflict!.targets!["1"]).toEqual({ kind: "road", target: 7 });
    applyEvent(s, { k: "combat", units: { "2": 15 }, pieces: { "road:7": 40 } });
    expect(s.conflict!.hp).toEqual({ u2: 15, "road:7": 40 });
    applyEvent(s, { k: "settler_left", settler: 2, seat: 1 });
    expect(s.conflict!.hp).toEqual({ "road:7": 40 });
  });
});

describe("war", () => {
  it("follows warnings, walls and sieges", () => {
    const s = baseState();
    s.buildings = [{ kind: "city", seat: 1, vertex: 9 }];
    applyEvent(s, { k: "attack_warning", at: 1000, by: 0, seat: 1, kind: "siege", target: 9, arrive_ms: 4000 });
    expect(s.conflict!.warnings).toEqual([{ by: 0, seat: 1, kind: "siege", target: 9, arrive: 4000 }]);
    applyEvent(s, { k: "attack_warning", at: 20000, by: 0, seat: 1, kind: "road", target: 3, arrive_ms: 21000 });
    expect(s.conflict!.warnings!.map((w) => w.kind)).toEqual(["road"]);
    applyEvent(s, { k: "wall_built", seat: 1, vertex: 9, built: true });
    expect(s.conflict!.walls).toEqual([9]);
    applyEvent(s, { k: "combat", units: {}, pieces: { "bld:9": 120 } });
    expect(s.conflict!.hp!["bld:9"]).toBe(120);
    applyEvent(s, { k: "piece_removed", at: 30000, seat: 1, kind: "city", target: 9, now_kind: "settlement", reason: "siege", points_after: 1 });
    applyEvent(s, { k: "wall_built", seat: 1, vertex: 9, built: false });
    expect(s.conflict!.hp!["bld:9"]).toBeUndefined();
    expect(s.conflict!.walls).toEqual([]);
    expect(s.buildings).toEqual([{ kind: "settlement", seat: 1, vertex: 9 }]);
  });
});

describe("soldiers' orders", () => {
  it("end with the plunder, with the piece, or with a new walk", () => {
    const s = baseState();
    s.settlers = [1, 2, 3].map((id) => ({ id, seat: 0, vertex: id, path: [], step: null, soldier: true }));
    const order = (id: number, kind: string, target: number) =>
      applyEvent(s, { k: "soldier_orders", seat: 0, soldiers: [id], kind, target });
    order(1, "plunder", 9);
    order(2, "siege", 9);
    order(3, "road", 9);
    applyEvent(s, { k: "plundered", seat: 1, by: 0, vertex: 9, lost_count: 1 });
    expect(Object.keys(s.conflict!.targets!)).toEqual(["2", "3"]);
    applyEvent(s, { k: "piece_removed", seat: 1, kind: "city", target: 9, now_kind: "settlement", reason: "siege" });
    expect(Object.keys(s.conflict!.targets!)).toEqual(["3"]);
    applyEvent(s, { k: "settler_path", settler: 3, path: [4] });
    expect(s.conflict!.targets).toEqual({});
  });
});
