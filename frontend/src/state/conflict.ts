// War (Raid and War): numbers from the game settings, for drawing life bars and offering orders.
// No rule is decided here; the server checks every order.
import type { AttackWarningView, BoardMsg, BuildKind, GameStateView, SettlerView } from "../protocol/types";
import { agePlayer, agesOn } from "./ages";

export interface ConflictLife {
  mode: string; soldier: number; settler: number; road: number; route: number; trainMs: number;
  settlement: number; city: number; megacity: number; wall: number;
}

type Raw = Record<string, unknown>;

/** The war settings the client needs (defaults as in engine/settings/models.py). */
export function conflictLife(settings: Raw): ConflictLife {
  const c = (settings["conflict"] as Raw | undefined) ?? {};
  const n = (k: string, d: number) => (typeof c[k] === "number" ? (c[k] as number) : d);
  return {
    mode: typeof c["mode"] === "string" ? (c["mode"] as string) : "peace",
    soldier: n("soldier_life", 50), settler: n("settler_life", 20), road: n("road_life", 50),
    route: n("route_life", 50), trainMs: n("train_ms", 10000),
    settlement: n("settlement_life", 100), city: n("city_life", 200), megacity: n("megacity_life", 300),
    wall: n("wall_life", 150),
  };
}

/** Whether sieges and Walls are on (the War variation). */
export function siegeOn(settings: Raw): boolean {
  return conflictLife(settings).mode === "war";
}

/** Full life of a building of ``kind`` (with its Wall, if it has one). */
export function buildingLife(life: ConflictLife, kind: string, walled: boolean): number {
  const base = kind === "megacity" ? life.megacity : kind === "city" ? life.city : life.settlement;
  return base + (walled ? life.wall : 0);
}

/** The life-bar key of a struck piece: ``road:<e>``, ``route:<e>`` or ``bld:<v>``. */
export function lifeKey(kind: string, target: number): string {
  return kind === "road" || kind === "route" ? `${kind}:${target}` : `bld:${target}`;
}

/** Whether this game is played with war (Raid or War). */
export function warOn(settings: Raw): boolean {
  return conflictLife(settings).mode !== "peace";
}

/** A number of the war settings (``conflict.<key>``). */
export function conflictNum(settings: Raw, key: string, fallback: number): number {
  const v = ((settings["conflict"] as Raw | undefined) ?? {})[key];
  return typeof v === "number" ? v : fallback;
}

/** Why an order cannot be given now: an error code (``errors:<code>``) and its values. */
export interface Block { code: string; params: Record<string, unknown> }

/** The age soldiers and attacks need with ages on, or null when they need none. */
export function attackAge(settings: Raw): number | null {
  return agesOn(settings) ? conflictNum(settings, "attack_age", 3) : null;
}

/** Whether ``seat`` may make soldiers, attack and build Walls now. Mirrors conflict.can_attack. */
export function canAttack(settings: Raw, state: GameStateView | null, seat: number | null): boolean {
  const p = seat === null ? undefined : state?.players.find((x) => x.seat === seat);
  if (!warOn(settings) || !p || p.resigned) return false;
  const age = attackAge(settings);
  return age === null || agePlayer(state, seat).age >= age;
}

/** Whether ``me`` may attack ``other`` now, as far as this player can see. Mirrors conflict.attackable
 * (the setup truce and the friendly raider are left to the server). */
export function attackable(settings: Raw, state: GameStateView | null, me: number | null, other: number): boolean {
  if (me === other || !canAttack(settings, state, me)) return false;
  const p = state?.players.find((x) => x.seat === other);
  if (!p || p.resigned || !p.setup.done) return false;
  if (agesOn(settings) && agePlayer(state, other).age < conflictNum(settings, "min_target_age", 2)) return false;
  const upOnly = ((settings["conflict"] as Raw | undefined) ?? {})["attack_up_only"] === true;
  const mine = state?.players.find((x) => x.seat === me)?.points;
  return !upOnly || p.points === undefined || mine === undefined || p.points >= mine;
}

/** ``seat``'s soldiers that can take an order: ashore and not training. */
export function army(state: GameStateView | null, seat: number | null): SettlerView[] {
  const training = state?.conflict?.training ?? {};
  return (state?.settlers ?? []).filter((s) => s.seat === seat && s.soldier && s.boat == null && !training[String(s.id)]);
}

/** Soldiers ``seat`` has plus those it is training. */
export function armySize(state: GameStateView | null, seat: number | null): number {
  const training = state?.conflict?.training ?? {};
  return (state?.settlers ?? []).filter((s) => s.seat === seat && (training[String(s.id)]?.soldier ?? s.soldier)).length;
}

/** Settlers that could go and train now: ashore, standing still, not building nor training. */
export function trainees(state: GameStateView | null, seat: number | null): SettlerView[] {
  const training = state?.conflict?.training ?? {};
  return (state?.settlers ?? []).filter((s) => s.seat === seat && !s.soldier && s.boat == null && !s.step && !s.path.length
    && !training[String(s.id)] && !state!.constructions.some((c) => c.builder === s.id));
}

/** The buildings a soldier can train in. */
export function trainingSpots(state: GameStateView | null, seat: number | null): number[] {
  return (state?.buildings ?? []).filter((b) => b.seat === seat && (b.kind === "city" || b.kind === "megacity")).map((b) => b.vertex);
}

/** Why ``seat`` cannot train one more soldier now, or null (cost aside). */
export function trainBlock(settings: Raw, state: GameStateView | null, seat: number | null): Block | null {
  if (!canAttack(settings, state, seat)) return { code: "conflict.too_early", params: { age: attackAge(settings) ?? 1 } };
  const max = conflictNum(settings, "army_max", 8);
  if (armySize(state, seat) >= max) return { code: "conflict.army_max", params: { max } };
  if (!trainingSpots(state, seat).length) return { code: "conflict.need_city", params: {} };
  if (!trainees(state, seat).length) return { code: "conflict.no_free_settler", params: {} };
  return null;
}

/** What ``me`` could send soldiers to now: rivals' buildings, roads and sea routes (with a land end). */
export function warTargets(settings: Raw, state: GameStateView | null, board: BoardMsg | null, me: number | null):
    { vertices: number[]; edges: number[] } {
  if (!state || !board || me === null) return { vertices: [], edges: [] };
  const foes = new Set(state.players.filter((p) => attackable(settings, state, me, p.seat)).map((p) => p.seat));
  const land = (v: number) => (board.vertices[v]?.hexes ?? []).some((h) => board.hexes[h]?.land);
  return {
    vertices: state.buildings.filter((b) => foes.has(b.seat)).map((b) => b.vertex),
    edges: [...state.roads, ...(state.routes ?? [])]
      .filter((r) => foes.has(r.seat) && (board.edges[r.edge]?.v ?? []).some(land)).map((r) => r.edge),
  };
}

/** Own buildings that could get a Wall. */
export function wallSpots(settings: Raw, state: GameStateView | null, seat: number | null): number[] {
  if (!siegeOn(settings) || !canAttack(settings, state, seat)) return [];
  const walls = new Set(state?.conflict?.walls ?? []);
  return (state?.buildings ?? []).filter((b) => b.seat === seat && !walls.has(b.vertex)).map((b) => b.vertex);
}

const SMALLER: Partial<Record<BuildKind, BuildKind>> = { megacity: "city", city: "settlement" };

/** Why the building on ``vertex`` cannot be besieged now, or null. Mirrors conflict._check_siege. */
export function siegeBlock(settings: Raw, state: GameStateView, vertex: number, now: number): Block | null {
  const until = state.conflict?.truce?.[String(vertex)];
  if (until !== undefined && until > now) return { code: "conflict.truce", params: { until } };
  const b = state.buildings.find((x) => x.vertex === vertex);
  if (!b) return null;
  const left = state.players.find((p) => p.seat === b.seat)?.pieces ?? {};
  let lower = SMALLER[b.kind];
  while (lower && (left[lower] ?? 1) <= 0) lower = SMALLER[lower];
  const count = conflictNum(settings, "protected_buildings", 2);
  const owned = state.buildings.filter((x) => x.seat === b.seat).length;
  return !lower && owned <= count ? { code: "conflict.protected", params: { count } } : null;
}

/** Attacks on ``seat`` announced and still coming (or just arrived), soonest first; one per target. */
export function attacksOn(state: GameStateView | null, seat: number | null, now: number, holdMs: number): AttackWarningView[] {
  const byTarget = new Map<string, AttackWarningView>();
  for (const w of state?.conflict?.warnings ?? []) {
    if (seat !== null && w.seat === seat && now <= w.arrive + holdMs) byTarget.set(`${w.kind}:${w.target}`, w);
  }
  return [...byTarget.values()].sort((a, b) => a.arrive - b.arrive);
}
