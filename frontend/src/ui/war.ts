// War texts: which help lines this game needs and the numbers in them. Pure (no DOM), so it
// is unit-tested; War.tsx shows them. Numbers come from the game's settings, never from here.
import type { TFunction } from "i18next";

import type { MenuItem } from "../input/controller";
import type { BuildKind, GameStateView } from "../protocol/types";
import { army, armySize, attackAge, canAttack, conflictLife, conflictNum, siegeOn, warOn } from "../state/conflict";
import { costOf, errorText, formatRes } from "./model";

type Settings = Record<string, unknown>;

export function ageRoman(age: number): string {
  return ["I", "II", "III"][age - 1] ?? String(age);
}

/** The war rules this game plays, in the order a player meets them (keys under ``hud:war.how``). */
export function warHelpKeys(settings: Settings): string[] {
  if (!warOn(settings)) return [];
  const siege = siegeOn(settings);
  return [...(attackAge(settings) === null ? [] : ["age"]), "train", "send", "fight", "cut", "plunder",
          ...(siege ? ["siege", "wall"] : ["noSiege"]), "defend"];
}

/** The values those lines (and the menu notes) show. */
export function warParams(t: TFunction, settings: Settings): Record<string, unknown> {
  const life = conflictLife(settings);
  const secs = (key: string, fallback: number) => Math.round(conflictNum(settings, key, fallback) / 1000);
  return {
    age: ageRoman(attackAge(settings) ?? 1), targetAge: ageRoman(conflictNum(settings, "min_target_age", 2)),
    cost: formatRes(t, costOf(settings, "soldier" as BuildKind)), seconds: Math.round(life.trainMs / 1000),
    max: conflictNum(settings, "army_max", 8),
    life: life.soldier, blow: conflictNum(settings, "soldier_attack", 5), road: life.road,
    plunderSecs: secs("plunder_ms", 10000), plunderMax: conflictNum(settings, "plunder_max", 3),
    settlement: life.settlement, city: life.city, megacity: life.megacity,
    protected: conflictNum(settings, "protected_buildings", 2), truce: secs("truce_ms", 60000),
    wall: formatRes(t, costOf(settings, "wall" as BuildKind)), wallLife: life.wall,
  };
}

const NOTED: readonly MenuItem["label"][] = ["soldier", "unsoldier", "cut", "plunder", "siege", "wall"];

/** The small line under a war order in the map menu: why it is not possible, or what it costs and does. */
export function warNote(t: TFunction, settings: Settings, item: MenuItem): string {
  if (item.blocked) return errorText(t, item.blocked.code, item.blocked.params);
  return NOTED.includes(item.label) ? t(`input:menuNote.${item.label}`, warParams(t, settings)) : "";
}

export type WarTip = "war_wait" | "war_train" | "war_attack" | "war_busy";

/** What the guide says about the war now: wait for the age, make soldiers, or send them. */
export function warTip(settings: Settings, state: GameStateView, seat: number): WarTip | null {
  if (!warOn(settings)) return null;
  if (!canAttack(settings, state, seat)) return "war_wait";
  if (armySize(state, seat) === 0) return "war_train";
  const targets = state.conflict?.targets ?? {};
  return army(state, seat).some((s) => !targets[String(s.id)]) ? "war_attack" : "war_busy";
}
