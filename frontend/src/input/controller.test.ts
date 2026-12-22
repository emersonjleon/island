import { describe, expect, it } from "vitest";

import { BoardGeometry, walkableNeighbours, type Pt } from "../board/geometry";
import type { BoardMsg, GameStateView, Intent, SettlerView } from "../protocol/types";
import type { Overlays, PickResult, Renderer } from "../render/Renderer";
import { GameStore } from "../state/store";
import { fixture } from "../testing/fixtures";
import { DEFAULT_BINDINGS } from "./bindings";
import { InputController, type MenuItem } from "./controller";

const UNIT = 60;

class FakeRenderer implements Renderer {
  pans: Pt[] = [];
  overlays: Overlays = {};
  nextPick: PickResult = null;
  async mount(): Promise<void> {}
  update(): void {}
  pick(): PickResult { return this.nextPick; }
  screenToWorld(x: number, y: number): Pt { return { x: x / UNIT, y: y / UNIT }; }
  worldToScreen(p: Pt): Pt { return { x: p.x * UNIT, y: p.y * UNIT }; }
  panBy(dx: number, dy: number): void { this.pans.push({ x: dx, y: dy }); }
  zooms: number[] = [];
  zoomAt(f: number): void { this.zooms.push(f); }
  centerOn(): void {}
  fit(): void {}
  setOverlays(o: Overlays): void { this.overlays = o; }
  destroy(): void {}
}

function setup(phase: GameStateView["phase"] = "setup") {
  const board = fixture<BoardMsg>("board.json");
  const geo = new BoardGeometry(board);
  const start = board.vertices.find((v) => walkableNeighbours(board, v.id).length === 3)!.id;
  const store = new GameStore();
  store.board = board;
  store.seat = 0;
  const settler: SettlerView = { id: 7, seat: 0, vertex: start, path: [], step: null };
  store.state = {
    phase, now: 0, viewer: 0, bank: {}, buildings: [], roads: [], constructions: [], robber: null,
    clock_started: phase !== "setup", next_roll_at: null, last_roll: null, dice_history: [], winner: null, finished_at: null,
    players: [{ seat: 0, name: "ana", colour: "red", pieces: {}, setup: { remaining: {}, done: false, settlements_built: 0 }, settlers: [7] }],
    settlers: [settler, { id: 8, seat: 1, vertex: start, path: [], step: null }],
    buildable: { roads: [], settlements: [], cities: [] },
  };
  const sent: Intent[] = [];
  const renderer = new FakeRenderer();
  let now = 1000;
  const menus: MenuItem[][] = [];
  const input = new InputController({
    store, renderer, bindings: DEFAULT_BINDINGS, now: () => now,
    send: (i) => { sent.push(i); return `c${sent.length}`; },
    showMenu: (_x, _y, items) => { menus.push(items); return () => {}; },
  });
  input.tick(16);
  return { board, geo, store, settler, sent, renderer, input, menus, start, setNow: (t: number) => (now = t) };
}

describe("InputController", () => {
  it("selects the player's own settler, never someone else's", () => {
    const { input, renderer } = setup();
    expect(input.selected).toEqual([7]);
    expect(renderer.overlays.selectedSettlers).toEqual([7]);
  });

  it("walks one step per key press toward the pressed direction", () => {
    const { input, sent, geo, start } = setup();
    input.action("move_up");
    expect(sent).toHaveLength(1);
    const m = sent[0] as Extract<Intent, { a: "move_settler" }>;
    expect(m).toMatchObject({ a: "move_settler", settler: 7, mode: "append" });
    expect(geo.vertex[m.to_vertex]!.y).toBeLessThan(geo.vertex[start]!.y);
    // No second order until the server confirms the first.
    input.tick(16);
    expect(sent).toHaveLength(1);
  });

  it("keeps walking while the key is held, queuing as each step ends", () => {
    const { input, sent, settler, setNow, start } = setup();
    input.action("move_up");
    const first = (sent[0] as Extract<Intent, { a: "move_settler" }>).to_vertex;
    // Server starts the step: 1000 -> 2500.
    settler.step = { edge: 0, from_v: start, to_v: first, t0: 1000, t1: 2500 };
    setNow(1100);
    input.tick(16);
    expect(sent).toHaveLength(1);          // too early
    setNow(2100);
    input.tick(16);
    expect(sent).toHaveLength(2);          // last 35 % of the step
    expect(sent[1]).toMatchObject({ a: "move_settler", settler: 7, mode: "append" });
    expect((sent[1] as Extract<Intent, { a: "move_settler" }>).to_vertex).not.toBe(start);
  });

  it("stops queuing when the key is released", () => {
    const { input, sent, settler, setNow, start } = setup();
    input.action("move_up");
    const first = (sent[0] as Extract<Intent, { a: "move_settler" }>).to_vertex;
    settler.step = { edge: 0, from_v: start, to_v: first, t0: 1000, t1: 2500 };
    (input as unknown as { keyUp(e: { code: string }): void }).keyUp({ code: "KeyW" });
    setNow(2400);
    input.tick(16);
    expect(sent).toHaveLength(1);
  });

  it("build mode walks the settler to the spot, then builds when it arrives", () => {
    const { input, sent, settler, store, board, start } = setup();
    const target = walkableNeighbours(board, walkableNeighbours(board, start)[0]!)
      .find((v) => v !== start)!;
    store.state!.buildable = { roads: [], settlements: [target], cities: [] };
    input.action("build_settlement");
    expect(input.mode).toEqual({ kind: "settlement", focus: target });
    input.action("confirm");
    expect(input.mode).toBeNull();
    expect(sent[0]).toEqual({ a: "move_settler", settler: 7, to_vertex: target, mode: "replace" });
    input.tick(16);
    expect(sent).toHaveLength(1);
    settler.vertex = target;               // arrived
    input.tick(16);
    expect(sent[1]).toEqual({ a: "build", kind: "settlement", vertex: target, settler: 7 });
    input.tick(16);
    expect(sent).toHaveLength(2);
  });

  it("builds at once when the settler already stands on the spot", () => {
    const { input, sent, store, start } = setup();
    store.state!.buildable = { roads: [], settlements: [start], cities: [] };
    input.action("build_settlement");
    input.action("confirm");
    expect(sent).toEqual([{ a: "build", kind: "settlement", vertex: start, settler: 7 }]);
  });

  it("roads can be built from either end of the edge", () => {
    const { input, sent, store, board, start } = setup();
    const edge = board.vertices[start]!.adj_e.find((e) => board.edges[e]!.hexes.some((h) => board.hexes[h]!.land))!;
    store.state!.buildable = { roads: [edge], settlements: [], cities: [] };
    input.action("build_road");
    input.action("confirm");
    expect(sent).toEqual([{ a: "build", kind: "road", edge, settler: 7 }]);
  });

  it("after setup, builds without a settler unless the game requires one", () => {
    const { input, sent, store } = setup("running");
    store.state!.players[0]!.setup.done = true;
    store.state!.buildable = { roads: [], settlements: [], cities: [3] };
    input.action("build_city");
    input.action("confirm");
    expect(sent).toEqual([{ a: "build", kind: "city", vertex: 3 }]);
  });

  it("builds a megacity on a highlighted city with M and Enter", () => {
    const { input, sent, store } = setup("running");
    store.state!.players[0]!.setup.done = true;
    store.state!.buildable = { roads: [], settlements: [], cities: [], megacities: [3] };
    input.action("build_megacity");
    input.action("confirm");
    expect(sent).toEqual([{ a: "build", kind: "megacity", vertex: 3 }]);
  });

  it("builds a sea route with N and Enter, never with a settler, and highlights its edges", () => {
    const { input, sent, store, board, renderer } = setup("running");
    store.state!.players[0]!.setup.done = true;
    store.settings = { settlers: { builder_required: "always" }, navigation: { enabled: true } };
    const sea = board.edges.find((e) => e.hexes.every((h) => !board.hexes[h]!.land))!.id;
    store.state!.buildable = { roads: [], settlements: [], cities: [], routes: [sea] };
    input.action("build_route");
    input.tick(16);
    expect(renderer.overlays.edges).toEqual([sea]);
    input.action("confirm");
    expect(sent).toEqual([{ a: "build", kind: "route", edge: sea }]);
  });

  it("F switches the camera between the starting island and the whole map", () => {
    const { input, renderer } = setup("running");
    const shown: string[] = [];
    let next: "home" | "all" = "home";
    (renderer as unknown as { toggleFit(): string }).toggleFit = () => { shown.push(next); next = next === "home" ? "all" : "home"; return shown.at(-1)!; };
    input.action("fit_view");
    input.action("fit_view");
    expect(shown).toEqual(["home", "all"]);
    expect(DEFAULT_BINDINGS.fit_view).toContain("KeyF");
  });

  it("build mode follows candidates that appear while it is open", () => {
    const { input, store, start } = setup();
    const modes: (number | null)[] = [];
    (input as unknown as { opts: { onMode: (m: { count: number } | null) => void } }).opts.onMode = (m) => modes.push(m && m.count);
    input.action("build_settlement");
    expect(input.mode!.focus).toBeNull();
    store.state!.buildable = { roads: [], settlements: [start], cities: [] };
    input.tick(16);
    expect(input.mode!.focus).toBe(start);
    expect(modes).toEqual([0, 1]);
  });

  it("after a setup settlement is finished, opens road mode on the edge next to it", () => {
    const { input, store, board, start, renderer } = setup();
    const me = store.state!.players[0]!;
    me.setup = { remaining: { road: 1 }, done: false, settlements_built: 1 };
    const next = board.edges.filter((e) => e.v.includes(start)).map((e) => e.id);
    const far = board.edges.find((e) => !e.v.includes(start))!.id;
    store.state!.buildings = [{ kind: "settlement", seat: 0, vertex: start }];
    store.state!.buildable = { roads: [far, ...next], settlements: [], cities: [] };
    input.tick(16);
    expect(input.mode).toMatchObject({ kind: "road", prompt: true });
    expect(next).toContain(input.mode!.focus);
    expect(renderer.overlays).toMatchObject({ colour: "red", focusEdge: input.mode!.focus });
    // Pressing the road button (or R) now keeps the prompt's road mode open.
    input.action("build_road");
    expect(input.mode?.kind).toBe("road");
    input.action("build_road");
    expect(input.mode).toBeNull();
  });

  it("does not prompt for a road once setup roads are done", () => {
    const { input, store, start } = setup();
    store.state!.players[0]!.setup = { remaining: {}, done: false, settlements_built: 1 };
    store.state!.buildings = [{ kind: "settlement", seat: 0, vertex: start }];
    store.state!.buildable = { roads: [1, 2], settlements: [], cities: [] };
    input.tick(16);
    expect(input.mode).toBeNull();
  });

  it("a road building card opens road mode for each free road", () => {
    const { input, sent, store } = setup("running");
    const infos: unknown[] = [];
    (input as unknown as { opts: { onMode: (m: unknown) => void } }).opts.onMode = (m) => infos.push(m);
    store.state!.players[0]!.setup.done = true;
    store.state!.dev_cards = { deck_left: 0, army: null, players: { "0": { knights: 0, cards: [], free_roads: 2 } } };
    input.tick(16);
    expect(input.mode).toBeNull();                       // waits for the road candidates
    store.state!.buildable = { roads: [4, 5], settlements: [], cities: [] };
    input.tick(16);
    expect(input.mode?.kind).toBe("road");
    expect(infos.at(-1)).toMatchObject({ kind: "road", count: 2, free: 2 });
    input.action("confirm");
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ a: "build", kind: "road" });
    expect(input.mode).toBeNull();
    // The first free road started: road mode opens again for the second one.
    store.state!.dev_cards.players["0"]!.free_roads = 1;
    store.state!.buildable = { roads: [5], settlements: [], cities: [] };
    input.tick(16);
    expect(input.mode).toMatchObject({ kind: "road", focus: 5 });
    expect(infos.at(-1)).toMatchObject({ free: 1 });
    // Escape closes it for good; it does not keep coming back.
    input.action("cancel");
    input.tick(16);
    expect(input.mode).toBeNull();
  });

  it("a bought sea route opens route mode again for its free segment", () => {
    const { input, store } = setup("running");
    const infos: unknown[] = [];
    (input as unknown as { opts: { onMode: (m: unknown) => void } }).opts.onMode = (m) => infos.push(m);
    store.state!.players[0]!.setup.done = true;
    store.state!.constructions = [{ id: 1, seat: 0, kind: "route", target: 3, builder: null, t0: 0, t1: 100, paid: { lumber: 1, wool: 1 } }];
    store.state!.buildable = { roads: [], settlements: [], cities: [], routes: [4], free_routes: 1 };
    input.tick(16);
    expect(input.mode).toBeNull();                       // waits for the first segment
    store.state!.constructions = [];
    store.state!.buildable = { roads: [], settlements: [], cities: [], routes: [4, 6], free_routes: 1 };
    input.tick(16);
    expect(input.mode?.kind).toBe("route");
    expect(infos.at(-1)).toMatchObject({ kind: "route", free: 1 });
  });

  it("still walks a builder for setup pieces after the dice clock has started", () => {
    const { input, sent, store, board, start } = setup("running");
    const target = walkableNeighbours(board, walkableNeighbours(board, start)[0]!).find((v) => v !== start)!;
    store.state!.buildable = { roads: [], settlements: [target], cities: [] };
    input.action("build_settlement");
    input.action("confirm");
    expect(sent).toEqual([{ a: "move_settler", settler: 7, to_vertex: target, mode: "replace" }]);
  });

    it("Tab cycles build candidates and Esc leaves build mode", () => {
    const { input, store } = setup();
    store.state!.buildable = { roads: [], settlements: [3, 40, 90], cities: [] };
    input.action("build_settlement");
    const seen = new Set<number | null>();
    for (let i = 0; i < 3; i++) { seen.add(input.mode!.focus); input.action("select_next"); }
    expect(seen).toEqual(new Set([3, 40, 90]));
    input.action("cancel");
    expect(input.mode).toBeNull();
  });

  it("right-click walks, or offers a menu when something can be built there", () => {
    const { input, sent, renderer, menus, store, start } = setup();
    const target = start;
    const call = (input as unknown as { rightClick(p: Pt, shift: boolean): void });
    renderer.nextPick = { kind: "vertex", id: target };
    call.rightClick({ x: 0, y: 0 }, false);
    expect(sent).toEqual([{ a: "move_settler", settler: 7, to_vertex: target, mode: "replace" }]);
    store.state!.buildable = { roads: [], settlements: [target], cities: [] };
    call.rightClick({ x: 0, y: 0 }, false);
    expect(menus[0]!.map((m) => m.label)).toEqual(["walk", "settlement"]);
  });

  it("a rejected move frees the settler for new orders", () => {
    const { input, sent } = setup();
    input.action("move_up");
    input.rejected(sent[0]);
    (input as unknown as { held: Set<string> }).held.add("move_up");
    input.tick(16);
    expect(sent).toHaveLength(2);
  });

  it("Shift+WASD pans the camera instead of walking", () => {
    const { input, sent, renderer } = setup();
    input.action("camera_left");
    input.tick(100);
    expect(sent).toHaveLength(0);
    expect(renderer.pans.at(-1)!.x).toBeGreaterThan(0);
  });

  it("spectators cannot give orders", () => {
    const { input, sent, store } = setup();
    store.seat = null;
    input.tick(16);
    input.action("move_up");
    expect(sent).toHaveLength(0);
  });

  describe("touch", () => {
    type Ev = { pointerType: string; pointerId: number; clientX: number; clientY: number; timeStamp: number; button: number; shiftKey: boolean };
    const ev = (id: number, x: number, y: number, t: number): Ev =>
      ({ pointerType: "touch", pointerId: id, clientX: x, clientY: y, timeStamp: t, button: 0, shiftKey: false });
    const priv = (input: InputController) => input as unknown as {
      pointerDown(e: Ev): void; pointerMove(e: Ev): void; pointerUp(e: Ev, cancelled?: boolean): void;
    };

    it("a tap in build mode builds the highlighted spot nearest the finger", () => {
      const { input, sent, store, geo, start } = setup();
      store.state!.buildable = { roads: [], settlements: [start], cities: [] };
      input.action("build_settlement");
      const at = { x: geo.vertex[start]!.x * UNIT + 15, y: geo.vertex[start]!.y * UNIT - 10 };
      const p = priv(input);
      p.pointerDown(ev(1, at.x, at.y, 0));
      p.pointerUp(ev(1, at.x, at.y, 80));
      expect(sent).toEqual([{ a: "build", kind: "settlement", vertex: start, settler: 7 }]);
      expect(input.mode).toBeNull();
    });

    it("a tap far from every highlighted spot keeps build mode open and sends nothing", () => {
      const { input, sent, store, geo, start } = setup();
      store.state!.buildable = { roads: [], settlements: [start], cities: [] };
      input.action("build_settlement");
      input.tap({ x: geo.vertex[start]!.x * UNIT + 200, y: geo.vertex[start]!.y * UNIT });
      expect(sent).toEqual([]);
      expect(input.mode).not.toBeNull();
    });

    it("a tap on our settler selects it; a tap on the board walks there", () => {
      const { input, sent, renderer, start } = setup();
      input.select([]);
      renderer.nextPick = { kind: "settler", id: 7 };
      input.tap({ x: 0, y: 0 });
      expect(input.selected).toEqual([7]);
      expect(sent).toEqual([]);
      renderer.nextPick = { kind: "vertex", id: start };
      input.tap({ x: 0, y: 0 });
      expect(sent).toEqual([{ a: "move_settler", settler: 7, to_vertex: start, mode: "replace" }]);
    });

    it("dragging one finger pans the camera and does not count as a tap", () => {
      const { input, sent, renderer, start } = setup();
      renderer.nextPick = { kind: "vertex", id: start };
      const p = priv(input);
      p.pointerDown(ev(1, 100, 100, 0));
      p.pointerMove(ev(1, 140, 120, 30));
      p.pointerUp(ev(1, 140, 120, 60));
      expect(renderer.pans).toContainEqual({ x: 40, y: 20 });
      expect(sent).toEqual([]);
    });

    it("two fingers pinch-zoom", () => {
      const { input, sent, renderer } = setup();
      const p = priv(input);
      p.pointerDown(ev(1, 100, 100, 0));
      p.pointerDown(ev(2, 200, 100, 0));
      p.pointerMove(ev(2, 300, 100, 20));
      p.pointerUp(ev(2, 300, 100, 40));
      p.pointerUp(ev(1, 100, 100, 40));
      expect(renderer.zooms[0]).toBeCloseTo(2);
      expect(sent).toEqual([]);
    });
  });
});

describe("war by touch", () => {
  /** A War game: a settler (7) and two soldiers (20, 21) of ours in our city, and a rival's city next to a road. */
  function war(over: Record<string, unknown> = {}) {
    const g = setup("running");
    g.store.settings = { conflict: { mode: "war", ...over }, settlers: { leave_after_setup: false },
      economy: { costs: { soldier: { ore: 1 }, wall: { brick: 1 } } } };
    const land = g.board.vertices.filter((v) => walkableNeighbours(g.board, v.id).length === 3).map((v) => v.id);
    const foe = land[land.length - 1]!;
    const s = g.store.state!;
    s.players[0]!.setup.done = true;
    s.players[0]!.hand = { ore: 5, brick: 5 };
    s.players.push({ seat: 1, name: "bea", colour: "blue", pieces: { settlement: 3 }, setup: { remaining: {}, done: true, settlements_built: 2 }, settlers: [8] });
    s.settlers = [g.settler, { id: 8, seat: 1, vertex: foe, path: [], step: null },
      { id: 20, seat: 0, vertex: g.start, path: [], step: null, soldier: true },
      { id: 21, seat: 0, vertex: g.start, path: [], step: null, soldier: true }];
    s.buildings = [{ kind: "city", seat: 0, vertex: g.start }, { kind: "city", seat: 1, vertex: foe }];
    const edge = g.board.vertices[foe]!.adj_e[0]!;
    s.roads = [{ edge, seat: 1 }];
    const at = (v: number) => g.renderer.worldToScreen(g.geo.vertex[v]!);
    return { ...g, foe, edge, at, s };
  }

  it("offers training when a chosen settler standing in the city is tapped again", () => {
    const { input, renderer, menus, sent, start, at } = war();
    renderer.nextPick = { kind: "settler", id: 7 };
    input.tap(at(start));
    const item = menus[0]!.find((x) => x.label === "soldier")!;
    expect(menus[0]!.map((x) => x.label)).not.toContain("walk");
    item.run();
    expect(sent).toEqual([{ a: "train_soldier", settler: 7, soldier: true }]);
  });

  it("says why an order is not possible", () => {
    const { input, renderer, menus, start, at, s } = war();
    s.players[0]!.hand = {};
    renderer.nextPick = { kind: "settler", id: 7 };
    input.tap(at(start));
    expect(menus[0]!.find((x) => x.label === "soldier")!.blocked?.code).toBe("conflict.cannot_afford");
  });

  it("reaches a rival's building under its settler, with every soldier", () => {
    const { input, renderer, menus, sent, foe, at } = war();
    renderer.nextPick = { kind: "settler", id: 8 };
    input.tap(at(foe));
    menus[0]!.find((x) => x.label === "siege")!.run();
    expect(sent).toEqual([{ a: "soldier_target", soldiers: [20, 21], kind: "siege", target: foe }]);
  });

  it("picks what to attack among the rival's pieces, in red", () => {
    const { input, renderer, sent, menus, foe, edge, geo, at } = war();
    input.startAttack(1);
    input.tick(16);
    expect(renderer.overlays).toMatchObject({ aim: "attack", vertices: [foe], edges: [edge] });
    input.tap(renderer.worldToScreen(geo.edgeMid[edge]!));
    expect(sent).toEqual([{ a: "soldier_target", soldiers: [20], kind: "road", target: edge }]);
    input.startAttack(2);
    input.tap(at(foe));
    expect(menus[0]!.map((x) => x.label)).toEqual(["plunder", "siege"]);
  });

  it("walks the settler to the city and trains it on arrival", () => {
    const { input, sent, settler, start, board, setNow } = war();
    settler.vertex = walkableNeighbours(board, start)[0]!;
    input.trainSoldier();
    expect(sent).toEqual([{ a: "move_settler", settler: 7, to_vertex: start, mode: "replace" }]);
    settler.vertex = start;
    setNow(2000);
    input.tick(16);
    expect(sent[1]).toEqual({ a: "train_soldier", settler: 7, soldier: true });
  });

  it("sends the army to defend and calls an attack off", () => {
    const { input, sent, s, foe, board } = war();
    const home = walkableNeighbours(board, foe)[0]!;
    input.defend({ kind: "siege", target: home });
    expect(sent.map((i) => (i as { settler?: number }).settler)).toEqual([20, 21]);
    s.conflict = { targets: { "20": { kind: "siege", target: foe } } };
    input.callOff();
    expect(sent[2]).toEqual({ a: "soldier_target", soldiers: [20], kind: "none" });
  });
});
