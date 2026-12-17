// War (Raid): numbers from the game settings, for drawing life bars and offering orders.
// No rule is decided here; the server checks every order.

export interface ConflictLife {
  mode: string; soldier: number; settler: number; road: number; route: number; trainMs: number;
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
  };
}

/** Whether this game is played with war (Raid or War). */
export function warOn(settings: Raw): boolean {
  return conflictLife(settings).mode !== "peace";
}
