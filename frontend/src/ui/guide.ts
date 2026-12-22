// The in-game guide: what a new player should do next. Pure (no DOM), so it is
// unit-tested; Guide.tsx shows the step and the help dialog.
import type { GameStateView } from "../protocol/types";
import { warTip, type WarTip } from "./war";

type Settings = Record<string, unknown>;

/** Tips shown in turn once your setup is done; each stays for ``TIP_ROLLS`` rolls. */
export const TIPS = ["produce", "roads", "settle", "city", "trade", "robber", "cards", "goal"] as const;
export const TIP_ROLLS = 3;

export type GuideStep =
  | { key: "setup_settlement" | "setup_road"; step: number; total: number }
  | { key: "building"; kind: string }
  | { key: "wait_clock" }
  | { key: "tip"; tip: (typeof TIPS)[number] | "party" | WarTip; index: number };

function setupCount(settings: Settings, kind: "settlements" | "roads", fallback: number): number {
  const setup = settings["setup"] as Record<string, unknown> | undefined;
  const v = setup?.[kind];
  return typeof v === "number" ? v : fallback;
}

/** The guide's step for ``seat``, or null when there is nothing to say (spectator, game over). */
export function guideStep(state: GameStateView, seat: number | null, settings: Settings): GuideStep | null {
  if (seat === null || state.phase === "finished") return null;
  const me = state.players.find((p) => p.seat === seat);
  if (!me || me.resigned) return null;
  if (!me.setup.done) {
    const mine = state.constructions.find((c) => c.seat === seat && c.setup);
    if (mine) return { key: "building", kind: mine.kind };
    const left = me.setup.remaining;
    const settlements = left.settlement ?? 0;
    const roads = left.road ?? 0;
    const total = setupCount(settings, "settlements", 2) + setupCount(settings, "roads", 2);
    const step = total - settlements - roads + 1;
    const key = settlements > 0 && roads <= settlements ? "setup_settlement" : "setup_road";
    return { key, step, total };
  }
  if (!state.clock_started) return { key: "wait_clock" };
  const turn = Math.floor(state.dice_history.length / TIP_ROLLS);
  // With war, every other tip says what to do about it now.
  const war = warTip(settings, state, seat);
  if (war && turn % 2 === 1) return { key: "tip", tip: war, index: turn };
  const index = (war ? turn / 2 : turn) % TIPS.length;
  // Party mode: the first tip says to grab the cards on the hexes.
  const party = (settings["party"] as Record<string, unknown> | undefined)?.["enabled"] === true;
  const tip = party && TIPS[index] === "produce" ? "party" : TIPS[index]!;
  return { key: "tip", tip, index };
}
