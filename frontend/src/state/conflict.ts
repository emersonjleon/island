// War (Raid and War): numbers from the game settings, for drawing life bars and offering orders.
// No rule is decided here; the server checks every order.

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
