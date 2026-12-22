// Story mode: the mission as the server sends it (``state.mission`` and ``mission_progress``).

export interface MissionObjective {
  id: string; kind: string; need: number; have: number; done: boolean;
  /** Being counted now (with ordered objectives, only one at a time). */
  active: boolean;
  /** The corners to go to (empty when it is not about a place). */
  at: number[];
}

export interface MissionView {
  id: string; seat: number; result: "won" | "lost" | null; stars: number; star_ms: number[];
  objectives: MissionObjective[];
}

type WithMission = { mission?: MissionView | Record<string, never> };

/** The mission being played, or null in an ordinary game (the server sends an empty object). */
export function missionOf(state: WithMission | null | undefined): MissionView | null {
  const m = state?.mission;
  return m && "objectives" in m ? (m as MissionView) : null;
}

/** Whether points decide the game: always, but in missions with other objectives. */
export function scoreMatters(state: WithMission | null | undefined): boolean {
  const m = missionOf(state);
  return m === null || m.objectives.some((o) => o.kind === "points");
}

/** The corners to mark on the map: those of the objectives being counted now. */
export function missionTargets(state: WithMission | null | undefined): number[] {
  return (missionOf(state)?.objectives ?? []).filter((o) => o.active).flatMap((o) => o.at);
}
