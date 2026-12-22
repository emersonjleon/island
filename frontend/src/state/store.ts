// GameStore: the client's mirror of the server state. Reducers only assign the
// resulting values that events carry; no game rule lives here. No DOM or Pixi
// imports, so a later 3D renderer reuses it unchanged.
import type {
  BoardMsg, BoardParts, BuildKind, ConstructionView, DevCardKind, DevCardsPlayer, DevCardsView, GameEvent, GameStateView, PlayerView,
  BoatView, ConflictView, ResMap, Resource, ServerMsg, SettlerView, StatsView,
} from "../protocol/types";
import { EDGE_KINDS } from "../protocol/types";
import { applyAgeEvent } from "./ages";
import { lifeKey } from "./conflict";

export type Listener = (store: GameStore) => void;

export class GameStore {
  board: BoardMsg | null = null;
  state: GameStateView | null = null;
  seat: number | null = null;
  gameCode = "";
  /** Game settings from the welcome message (JSON as the server sent it). */
  settings: Record<string, unknown> = {};
  /** Last applied ``seq`` of this audience's stream. */
  seq = 0;
  /** Bumps on every change; renderers redraw static layers when it moves. */
  version = 0;
  lastEvents: GameEvent[] = [];
  /** Seats whose player has no connection open right now (from presence frames). */
  offline = new Set<number>();
  /** Seats that announced a connection at some point (people, never bots). */
  private connected = new Set<number>();
  private listeners = new Set<Listener>();

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  /** Apply one server message. Returns "gap" when an events batch skipped a seq (caller should sync). */
  apply(msg: ServerMsg): "ok" | "gap" | "ignored" {
    switch (msg.t) {
      case "welcome":
        // A fresh socket: until the others answer, everyone seen before counts as away.
        this.offline = new Set([...this.connected].filter((s) => s !== msg.seat));
        this.seat = msg.seat;
        this.settings = msg.settings;
        this.gameCode = msg.game;
        return this.changed();
      case "board":
        this.board = indexBoard(msg);
        return this.changed();
      case "state":
        this.state = msg.state;
        this.seq = msg.seq;
        this.lastEvents = [];
        return this.changed();
      case "events":
        if (!this.state) return "ignored";
        if (msg.seq <= this.seq) return "ignored";
        if (msg.seq !== this.seq + 1) return "gap";
        this.seq = msg.seq;
        this.state.now = msg.now;
        for (const ev of msg.events) {
          if (this.board && (ev.k === "revealed" || ev.k === "numbers_revealed")) this.board = applyBoardEvent(this.board, ev);
          applyEvent(this.state, ev);
          if (ev.k === "sight" && this.board && this.state.viewer === num(ev.seat)) applySight(this.state, this.board, ev.in_sight as number[]);
        }
        // The fog lifts when the game ends: the server has just shown the whole island.
        if (this.board?.partial && this.state.phase === "finished") this.board = { ...this.board, partial: false };
        this.lastEvents = msg.events;
        return this.changed();
      default:
        return "ignored";
    }
  }

  /** A seat connected or dropped. Seats are taken as online until told otherwise. */
  setPresence(seat: number, online: boolean): void {
    if (online) this.connected.add(seat);
    if (online === !this.offline.has(seat)) return;
    if (online) this.offline.delete(seat);
    else this.offline.add(seat);
    this.changed();
  }

  player(seat: number): PlayerView | undefined {
    return this.state?.players.find((p) => p.seat === seat);
  }

  colourOf(seat: number): string {
    return this.player(seat)?.colour ?? "grey";
  }

  private changed(): "ok" {
    this.version += 1;
    for (const fn of this.listeners) fn(this);
    return "ok";
  }
}

const num = (v: unknown): number => v as number;

/** The board with hexes, vertices and edges stored at their ids. A partial board
 * (Growing sight) leaves holes: use ``known`` to loop over what is there. */
export function indexBoard(msg: BoardMsg): BoardMsg {
  const at = <T extends { id: number }>(items: T[]): T[] => {
    const out: T[] = [];
    for (const item of items) if (item) out[item.id] = item;
    return out;
  };
  return { ...msg, hexes: at(msg.hexes), vertices: at(msg.vertices), edges: at(msg.edges) };
}

/** The entries of a board list that are known (skips the holes of a partial board). */
export function known<T>(items: T[]): T[] {
  return items.filter((x) => x !== undefined);
}

/** A new board with newly seen land (``revealed``) or newly shown numbers (``numbers_revealed``). */
export function applyBoardEvent(board: BoardMsg, ev: GameEvent): BoardMsg {
  if (ev.k === "revealed") {
    const parts = ev.board as BoardParts;
    const next = indexBoard({ ...board, hexes: [...known(board.hexes), ...parts.hexes],
                              vertices: [...known(board.vertices), ...parts.vertices],
                              edges: [...known(board.edges), ...parts.edges] });
    const fish = new Set(board.fishing.map((f) => f.hex));
    const harbors = new Set(board.harbors.map((h) => h.edge));
    next.fishing = [...board.fishing, ...parts.fishing.filter((f) => !fish.has(f.hex))];
    next.harbors = [...board.harbors, ...parts.harbors.filter((h) => !harbors.has(h.edge))];
    return next;
  }
  const tokens = (ev.tokens ?? {}) as Record<string, number>;
  const hexes = board.hexes.slice();
  for (const [id, token] of Object.entries(tokens)) {
    const h = hexes[Number(id)];
    if (h) hexes[Number(id)] = { ...h, token: h.land ? token : h.token };
  }
  const fishing = board.fishing.map((f) => (String(f.hex) in tokens ? { ...f, token: tokens[String(f.hex)]! } : f));
  return { ...board, hexes, fishing };
}

/** Pieces standing on newly seen land replace what the client had at those places. */
function applyRevealedPieces(state: GameStateView, pieces: Partial<GameStateView>): void {
  const buildings = pieces.buildings ?? [];
  const at = new Set(buildings.map((b) => b.vertex));
  state.buildings = [...state.buildings.filter((b) => !at.has(b.vertex)), ...buildings];
  const roads = pieces.roads ?? [];
  const edges = new Set(roads.map((r) => r.edge));
  state.roads = [...state.roads.filter((r) => !edges.has(r.edge)), ...roads];
  if (pieces.routes) {
    const sea = new Set(pieces.routes.map((r) => r.edge));
    state.routes = [...(state.routes ?? []).filter((r) => !sea.has(r.edge)), ...pieces.routes];
  }
  if (pieces.boats) {
    const ids = new Set(pieces.boats.map((b) => b.id));
    state.boats = [...(state.boats ?? []).filter((b) => !ids.has(b.id)), ...pieces.boats];
  }
  const settlers = pieces.settlers ?? [];
  const sids = new Set(settlers.map((s) => s.id));
  state.settlers = [...state.settlers.filter((s) => !sids.has(s.id)), ...settlers];
  const cons = pieces.constructions ?? [];
  const cids = new Set(cons.map((c) => c.id));
  state.constructions = [...state.constructions.filter((c) => !cids.has(c.id)), ...cons];
  if (pieces.robber !== undefined && pieces.robber !== null) state.robber = pieces.robber;
}

/** The land in sight changed (any fog). Other players' settlers, constructions and the
 * robber out of sight go: with fog a player sees what happens only in their field of
 * vision. Their buildings and roads stay as last seen, except under Live fog, where
 * nothing of theirs shows out of sight. */
export function applySight(state: GameStateView, board: BoardMsg, inSight: number[]): void {
  const sight = new Set(inSight);
  if (state.visibility) state.visibility.in_sight = [...inSight];
  if (!state.visibility || state.visibility.map === "open") return;
  const vertexIn = (v: number) => (board.vertices[v]?.hexes ?? []).some((h) => sight.has(h));
  const edgeIn = (e: number) => (board.edges[e]?.hexes ?? []).some((h) => sight.has(h));
  const me = state.viewer;
  state.settlers = state.settlers.filter((s) => s.seat === me || vertexIn(s.vertex));
  if (state.boats) state.boats = state.boats.filter((b) => b.seat === me || vertexIn(b.vertex));
  state.constructions = state.constructions.filter((c) => c.seat === me
    || (EDGE_KINDS.includes(c.kind) ? edgeIn(c.target) : vertexIn(c.target)));
  if (state.robber !== null && !sight.has(state.robber)) state.robber = null;
  if (state.visibility.map !== "live_fog") return;
  // Live fog: nothing of the others shows out of sight, not even what was seen there.
  state.buildings = state.buildings.filter((b) => b.seat === me || vertexIn(b.vertex));
  state.roads = state.roads.filter((r) => r.seat === me || edgeIn(r.edge));
  if (state.routes) state.routes = state.routes.filter((r) => r.seat === me || edgeIn(r.edge));
}

function settler(state: GameStateView, id: number): SettlerView | undefined {
  return state.settlers.find((s) => s.id === id);
}

function boat(state: GameStateView, id: number): BoatView | undefined {
  return state.boats?.find((b) => b.id === id);
}

/** A boat seen for the first time (another player's boat sailing into sight). */
function boatFrom(state: GameStateView, ev: GameEvent, vertex: number): BoatView {
  const id = num(ev.boat);
  let b = boat(state, id);
  if (!b) {
    b = { id, seat: num(ev.seat), vertex, path: [], step: null };
    state.boats = [...(state.boats ?? []), b];
  }
  return b;
}

function setPlayer(state: GameStateView, seat: number, patch: Partial<PlayerView>): void {
  const p = state.players.find((x) => x.seat === seat);
  if (p) Object.assign(p, patch);
}

/** Assign the resulting values one event carries. Unknown kinds are ignored. */
export function applyEvent(state: GameStateView, ev: GameEvent): void {
  switch (ev.k) {
    case "clock_started":
      state.clock_started = true;
      state.next_roll_at = num(ev.next_roll_at);
      break;
    case "dice_rolled":
      state.last_roll = ev.dice as number[];
      state.dice_history = [...state.dice_history, num(ev.sum)];
      state.next_roll_at = ev.next_roll_at as number | null;
      if (typeof ev.deck_left === "number") state.dice_deck = { left: ev.deck_left };
      break;
    case "robber_moved":
      state.robber = ev.to_hex as number | null;   // null: it went where this player cannot see
      // The choice after a 7 ran out (a knight played meanwhile leaves it open).
      if (state.robber_choice?.until !== undefined && num(ev.at ?? state.now) >= state.robber_choice.until) state.robber_choice = {};
      break;
    case "robber_choice":
      state.robber_choice = { seat: num(ev.seat), until: num(ev.until) };
      break;
    case "robber_placed":
      state.robber_choice = {};
      break;
    case "game_paused":
      state.pause = { host: state.pause?.host ?? num(ev.seat), paused: true, by: num(ev.seat), at: num(ev.at ?? state.now),
        limit_ms: typeof ev.limit_ms === "number" ? ev.limit_ms : null };
      break;
    case "party_cards": {
      const piles = (state.party ??= {}).piles ??= {};
      piles[String(ev.token)] = { hex: num(ev.hex), resource: String(ev.resource), cards: num(ev.cards),
        stake: (ev.stake ?? {}) as Record<string, number>, expires_at: num(ev.expires_at) };
      break;
    }
    case "party_taken": {
      const piles = state.party?.piles;
      const pile = piles?.[String(ev.token)];
      if (piles && pile) {
        if (num(ev.left) > 0) pile.cards = num(ev.left);
        else delete piles[String(ev.token)];
      }
      break;
    }
    case "party_gone":
      delete state.party?.piles?.[String(ev.token)];
      break;
    case "game_resumed":
      state.pause = { host: state.pause?.host ?? null, paused: false, by: null, at: null, limit_ms: null };
      break;
    case "revealed":
      if (state.viewer === num(ev.seat)) {
        applyRevealedPieces(state, ev.pieces as Partial<GameStateView>);
        const vis = state.visibility;
        const ids = ((ev.board as BoardParts).hexes ?? []).map((h) => h.id);
        if (vis) vis.seen = [...new Set([...(vis.seen ?? []), ...ids])].sort((a, b) => a - b);
      }
      break;
    case "hand":
      setPlayer(state, num(ev.seat), ev.hand
        ? { hand: ev.hand as ResMap, hand_count: sum(ev.hand as ResMap) }
        : { hand_count: num(ev.hand_count) });
      break;
    case "points":
      setPlayer(state, num(ev.seat), { points: num(ev.points) });
      pushPoints(state, num(ev.seat), num(ev.at ?? state.now), num(ev.points));
      break;
    case "produced":
    case "settlers_gathered":
      addProduced(state, (ev.gains ?? {}) as Record<string, ResMap>);
      break;
    case "resigned":
      setPlayer(state, num(ev.seat), { resigned: true });
      break;
    case "island_dominion": {
      const holders = { ...(state.dominion?.holders ?? {}) };
      if (ev.seat === null || ev.seat === undefined) delete holders[String(ev.island)];
      else holders[String(ev.island)] = num(ev.seat);
      state.dominion = { holders };
      break;
    }
    case "longest_road":
      state.longest_road = { holder: ev.seat as number | null, lengths: { ...(ev.lengths as Record<string, number>) } };
      break;
    case "longest_sea_route":
      state.longest_sea_route = { holder: ev.seat as number | null, lengths: { ...(ev.lengths as Record<string, number>) } };
      break;
    case "settler_landed": {
      const s: SettlerView = { id: num(ev.settler), seat: num(ev.seat), vertex: num(ev.vertex), path: [], step: null };
      state.settlers = [...state.settlers.filter((x) => x.id !== s.id), s];
      const p = state.players.find((x) => x.seat === s.seat);
      if (p && !p.settlers.includes(s.id)) p.settlers = [...p.settlers, s.id];
      break;
    }
    case "settler_path": {
      const s = settler(state, num(ev.settler));
      if (s) s.path = ev.path as number[];
      dropTargets(state, (id) => id === num(ev.settler));   // a new order; an attack sends its own right after
      break;
    }
    case "settler_step": {
      const s = settler(state, num(ev.settler));
      if (s) {
        s.step = { edge: num(ev.edge), from_v: num(ev.from_v), to_v: num(ev.to_v), t0: num(ev.t0), t1: num(ev.t1) };
        // The engine pops the next vertex off the path when a step starts but only
        // sends settler_path when the path is (re)planned, so mirror the pop here.
        if (s.path[0] === s.step.to_v) s.path = s.path.slice(1);
      }
      break;
    }
    case "settler_arrived": {
      const s = settler(state, num(ev.settler));
      if (s) {
        s.vertex = num(ev.vertex);
        s.step = null;
      }
      break;
    }
    case "settler_boarded":
    case "settler_ashore": {
      const s = settler(state, num(ev.settler));
      if (s) {
        s.vertex = num(ev.vertex);
        s.step = null;
        s.path = [];
        s.boat = ev.k === "settler_boarded" ? num(ev.boat) : null;
      }
      break;
    }
    case "boat_launched": {
      const id = num(ev.boat);
      state.boats = [...(state.boats ?? []).filter((b) => b.id !== id),
        { id, seat: num(ev.seat), vertex: num(ev.vertex), path: [], step: null }];
      break;
    }
    case "boat_path": {
      const b = boat(state, num(ev.boat));
      if (b) b.path = ev.path as number[];
      break;
    }
    case "boat_step": {
      const b = boatFrom(state, ev, num(ev.from_v));
      b.step = { edge: num(ev.edge), from_v: num(ev.from_v), to_v: num(ev.to_v), t0: num(ev.t0), t1: num(ev.t1) };
      if (b.path[0] === b.step.to_v) b.path = b.path.slice(1);
      break;
    }
    case "boat_arrived": {
      const b = boatFrom(state, ev, num(ev.vertex));
      b.vertex = num(ev.vertex);
      b.step = null;
      for (const s of state.settlers) if (s.boat === b.id) s.vertex = b.vertex;
      break;
    }
    case "settler_sheltered": {
      const s = settler(state, num(ev.settler));
      if (s) s.sheltered = ev.inside === true;
      break;
    }
    case "soldier_training": {
      const c = conflictOf(state);
      c.training![String(ev.settler)] = { done: num(ev.done_ms), soldier: ev.soldier === true };
      break;
    }
    case "soldier_ready": {
      const c = conflictOf(state);
      delete c.training![String(ev.settler)];
      const s = settler(state, num(ev.settler));
      if (s && !ev.cancelled) {
        s.soldier = ev.soldier === true;
        delete c.hp![`u${s.id}`];
        delete c.targets![String(s.id)];
      }
      break;
    }
    case "soldier_orders": {
      const c = conflictOf(state);
      for (const id of ev.soldiers as number[]) {
        if (ev.kind === "none") delete c.targets![String(id)];
        else c.targets![String(id)] = { kind: String(ev.kind), target: num(ev.target) };
      }
      break;
    }
    case "plundered":
      dropTargets(state, (id, t) => t.kind === "plunder" && t.target === num(ev.vertex) && settler(state, id)?.seat === num(ev.by));
      break;
    case "combat": {
      const c = conflictOf(state);
      for (const [id, hp] of Object.entries((ev.units ?? {}) as Record<string, number>)) c.hp![`u${id}`] = hp;
      for (const [key, hp] of Object.entries((ev.pieces ?? {}) as Record<string, number>)) c.hp![key] = hp;
      break;
    }
    case "attack_warning": {
      const c = conflictOf(state);
      const now = num(ev.at ?? state.now);
      c.warnings = [...(c.warnings ?? []).filter((w) => w.arrive + WARNING_HOLD_MS > now),
        { by: num(ev.by), seat: num(ev.seat), kind: String(ev.kind), target: num(ev.target), arrive: num(ev.arrive_ms) }];
      break;
    }
    case "wall_built": {
      const c = conflictOf(state);
      const v = num(ev.vertex);
      c.walls = (c.walls ?? []).filter((x) => x !== v);
      if (ev.built !== false) c.walls.push(v);
      break;
    }
    case "guard":
      state.guard = { hexes: ev.hexes as number[] };
      break;
    case "piece_removed": {
      const kind = ev.kind as BuildKind;
      const target = num(ev.target);
      const seat = num(ev.seat);
      if (state.conflict?.hp) delete state.conflict.hp[lifeKey(kind, target)];
      dropTargets(state, (_, t) => t.target === target && (t.kind === kind || (t.kind === "siege" && kind !== "road" && kind !== "route")));
      if (kind === "road") state.roads = state.roads.filter((r) => r.edge !== target);
      else if (kind === "route") state.routes = (state.routes ?? []).filter((r) => r.edge !== target);
      else {
        const now = ev.now_kind as BuildKind | null | undefined;
        state.buildings = state.buildings.filter((b) => b.vertex !== target);
        if (now) state.buildings = [...state.buildings, { kind: now, seat, vertex: target }];
      }
      if (ev.points_after != null) {
        setPlayer(state, seat, { points: num(ev.points_after) });
        pushPoints(state, seat, num(ev.at ?? state.now), num(ev.points_after));
      }
      break;
    }
    case "settler_left": {
      const id = num(ev.settler);
      if (state.conflict) {
        delete state.conflict.hp?.[`u${id}`];
        delete state.conflict.targets?.[String(id)];
        delete state.conflict.training?.[String(id)];
      }
      state.settlers = state.settlers.filter((s) => s.id !== id);
      const p = state.players.find((x) => x.seat === num(ev.seat));
      if (p) p.settlers = p.settlers.filter((x) => x !== id);
      break;
    }
    case "dev_card_bought":
    case "dev_card_played":
    case "largest_army":
      applyDevCardEvent(state, ev);
      break;
    case "age_advance_started":
    case "age_advance_cancelled":
    case "age_reached":
    case "largest_population":
      applyAgeEvent(state, ev);
      break;
    case "offer_posted":
    case "offer_closed":
      applyOfferEvent(state, ev);
      break;
    case "construction_started": {
      if (ev.kind === "road" && ev.seat === state.viewer && !Object.values((ev.paid ?? {}) as ResMap).some((n) => n)) {
        const me = state.dev_cards?.players[String(ev.seat)];
        if (me?.free_roads) me.free_roads -= 1;           // a road building card's free road
      }
      const c: ConstructionView = {
        id: num(ev.id), seat: num(ev.seat), kind: ev.kind as BuildKind, target: num(ev.target),
        builder: ev.builder as number | null, t0: num(ev.t0), t1: num(ev.t1), paid: (ev.paid ?? {}) as ResMap,
      };
      state.constructions = [...state.constructions.filter((x) => x.id !== c.id), c];
      break;
    }
    case "construction_cancelled": {
      const id = num(ev.id);
      state.constructions = state.constructions.filter((c) => c.id !== id);
      break;
    }
    case "built": {
      const kind = ev.kind as BuildKind;
      const seat = num(ev.seat);
      const target = num(ev.target);
      state.constructions = state.constructions.filter((c) => !(c.target === target && c.kind === kind && c.seat === seat));
      if (kind === "road") state.roads = [...state.roads, { edge: target, seat }];
      else if (kind === "route") state.routes = [...(state.routes ?? []), { edge: target, seat }];
      else if (kind === "boat") { /* the boat comes with boat_launched */ }
      else state.buildings = [...state.buildings.filter((b) => b.vertex !== target), { kind, seat, vertex: target }];
      if (ev.points_after != null) {
        setPlayer(state, seat, { points: num(ev.points_after) });
        pushPoints(state, seat, num(ev.at ?? state.now), num(ev.points_after));
      }
      // Mirror engine/rules/setup.py on_built: before a player's setup is done, their
      // settlements and roads use up setup slots (the server sends no event for this).
      const p = state.players.find((x) => x.seat === seat);
      const left = p?.setup.remaining[kind] ?? 0;
      if (p && !p.setup.done && (kind === "settlement" || kind === "road") && left > 0) {
        p.setup = {
          ...p.setup,
          remaining: { ...p.setup.remaining, [kind]: left - 1 },
          settlements_built: p.setup.settlements_built + (kind === "settlement" ? 1 : 0),
        };
      }
      break;
    }
    case "setup_complete": {
      const p = state.players.find((x) => x.seat === num(ev.seat));
      if (p) p.setup = { ...p.setup, done: true };
      break;
    }
    case "buildable":
      if (state.viewer === num(ev.seat)) {
        state.buildable = {
          roads: ev.roads as number[], settlements: ev.settlements as number[],
          cities: ev.cities as number[], megacities: (ev.megacities as number[] | undefined) ?? [],
          routes: (ev.routes as number[] | undefined) ?? [],
          boats: (ev.boats as number[] | undefined) ?? [],
          free_routes: num(ev.free_routes ?? 0),
        };
      }
      break;
    case "game_over":
      state.phase = "finished";
      state.winner = ev.winner as number | null;
      state.finished_at = (ev.at as number | undefined) ?? state.now;
      state.end_reason = ev.reason === "resign" || ev.reason === "time" ? ev.reason : "target";
      for (const [seat, pts] of Object.entries(ev.points as Record<string, number>)) {
        setPlayer(state, Number(seat), { points: pts });
        pushPoints(state, Number(seat), state.finished_at, pts);
      }
      break;
    default:
      break;
  }
  if (state.phase === "setup" && state.clock_started) state.phase = "running";
}

/** How long after the first soldier arrives an attack warning stays on the map. */
export const WARNING_HOLD_MS = 5000;

/** Soldiers whose order is done (or gone) wait for a new one, as in the engine. */
function dropTargets(state: GameStateView, done: (id: number, t: { kind: string; target: number }) => boolean): void {
  const targets = state.conflict?.targets ?? {};
  for (const [id, t] of Object.entries(targets)) if (done(Number(id), t)) delete targets[id];
}

function conflictOf(state: GameStateView): ConflictView {
  state.conflict ??= {};
  state.conflict.hp ??= {};
  state.conflict.targets ??= {};
  state.conflict.training ??= {};
  return state.conflict;
}

function statsOf(state: GameStateView): StatsView {
  state.stats ??= { timeline: {}, produced: {} };
  return state.stats;
}

/** Mirror engine/rules/stats.py: a timeline entry whenever a seat's score changes. */
function pushPoints(state: GameStateView, seat: number, at: number, points: number): void {
  const tl = statsOf(state).timeline;
  const line = (tl[String(seat)] ??= []);
  const last = line[line.length - 1];
  if (!last || last[1] !== points) line.push([Math.max(at, last?.[0] ?? 0), points]);
}

function addProduced(state: GameStateView, gains: Record<string, ResMap>): void {
  const prod = statsOf(state).produced;
  for (const [seat, got] of Object.entries(gains)) {
    const mine = (prod[seat] ??= {});
    for (const [r, n] of Object.entries(got)) mine[r as Resource] = (mine[r as Resource] ?? 0) + (n ?? 0);
  }
}

function sum(m: ResMap): number {
  return Object.values(m).reduce((a, b) => a + (b ?? 0), 0);
}

function devState(state: GameStateView): DevCardsView {
  state.dev_cards ??= { deck_left: 0, army: null, players: {} };
  return state.dev_cards;
}

function devPlayerOf(dc: DevCardsView, seat: number): DevCardsPlayer {
  dc.players[String(seat)] ??= { knights: 0 };
  return dc.players[String(seat)]!;
}

/** Trade board events (stage 2); the cards themselves move with ``hand`` events. */
function applyOfferEvent(state: GameStateView, ev: GameEvent): void {
  const board = (state.trade_board ??= { offers: [] });
  const id = num(ev.offer);
  board.offers = board.offers.filter((o) => o.id !== id);
  if (ev.k === "offer_posted") {
    board.offers.push({
      id, seat: num(ev.seat), give: { ...(ev.give as ResMap) }, get: { ...(ev.get as ResMap) }, at: num(ev.at),
      expires_at: (ev.expires_at as number | null | undefined) ?? null,
      to: (ev.to as number[] | null | undefined) ?? null,
    });
    board.offers.sort((a, b) => a.id - b.id);
  }
}

/** Development card events (stage 2). */
function applyDevCardEvent(state: GameStateView, ev: GameEvent): void {
  const dc = devState(state);
  if (ev.k === "largest_army") {
    dc.army = ev.seat as number | null;
    for (const [seat, n] of Object.entries((ev.knights ?? {}) as Record<string, number>)) devPlayerOf(dc, Number(seat)).knights = n;
    return;
  }
  const seat = num(ev.seat);
  const p = devPlayerOf(dc, seat);
  const own = seat === state.viewer;
  if (ev.k === "dev_card_bought") {
    dc.deck_left = num(ev.deck_left);
    if (own || ev.card) {
      p.cards = [...(p.cards ?? []), { kind: ev.card as DevCardKind, at: num(ev.at), roll: state.dice_history.length }];
    }
    if (p.count !== undefined || !own) p.count = (p.count ?? 0) + 1;
    return;
  }
  // dev_card_played
  const kind = ev.card as DevCardKind;
  if (p.cards) {
    const i = p.cards.findIndex((c) => c.kind === kind && (c.roll ?? 0) < state.dice_history.length);
    const j = i >= 0 ? i : p.cards.findIndex((c) => c.kind === kind);
    if (j >= 0) p.cards = p.cards.filter((_, k) => k !== j);
  }
  if (p.count) p.count -= 1;
  if (own) {
    p.last_play = { at: num(ev.at), roll: state.dice_history.length };
    if (kind === "road_building") p.free_roads = (p.free_roads ?? 0) + num(ev.roads ?? 0);
  }
}
