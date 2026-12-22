// The in-game guide for new players: a small panel under the dice clock with the
// next step (setup) or a tip (later), and a "How to play" dialog with the rules
// and controls. Numbers come from the game's settings, never from the code.
import type { TFunction } from "i18next";
import { useState } from "preact/hooks";

import type { BuildKind, ResMap } from "../protocol/types";
import type { GameStore } from "../state/store";
import { Dialog, useEscape } from "./Dialog";
import { agesOn, unlockAge } from "../state/ages";
import { tiersOn } from "../state/devcards";
import { settlersStay } from "../state/settlers";
import { guideStep, type GuideStep } from "./guide";
import { costOf, formatRes, rollInterval, victoryTarget } from "./model";
import { PriceTable } from "./Prices";
import { WarHelp } from "./War";
import { warParams } from "./war";
import { warOn } from "../state/conflict";

const HIDDEN_KEY = "island.guide.hidden";

function readHidden(): boolean {
  try {
    return window.localStorage.getItem(HIDDEN_KEY) === "1";
  } catch {
    return false;
  }
}

function writeHidden(hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(HIDDEN_KEY, "1");
    else window.localStorage.removeItem(HIDDEN_KEY);
  } catch {
    // Private windows may refuse storage: the guide simply shows again next time.
  }
}

function num(settings: Record<string, unknown>, group: string, ...path: string[]): number | undefined {
  let cur: unknown = settings[group];
  for (const k of path) cur = cur && typeof cur === "object" ? (cur as Record<string, unknown>)[k] : undefined;
  return typeof cur === "number" ? cur : undefined;
}

/** Values the guide and help texts interpolate (costs, target, ratios). */
export function ruleParams(t: TFunction, settings: Record<string, unknown>): Record<string, unknown> {
  const cost = (kind: string) => formatRes(t, costOf(settings, kind as BuildKind));
  return {
    road: cost("road"), settlement: cost("settlement"), city: cost("city"), card: cost("dev_card"),
    target: victoryTarget(settings) ?? 10,
    seconds: Math.round((rollInterval(settings) ?? 20000) / 1000),
    limit: num(settings, "robber", "card_limit") ?? 7,
    ratio: num(settings, "economy", "trade", "bank_ratio") ?? 4,
    age2: formatRes(t, ageCost(settings, "age2")), age3: formatRes(t, ageCost(settings, "age3")),
    population: num(settings, "settlers", "largest_population", "points") ?? 2,
    route: cost("route"), dominion: num(settings, "board", "islands", "dominion_points") ?? 1,
    seaPoints: num(settings, "victory", "longest_sea_route", "points") ?? 1,
    others: num(settings, "party", "others_take") ?? 1, direct: num(settings, "party", "city_direct") ?? 1,
  };
}

function ageCost(settings: Record<string, unknown>, slot: "age2" | "age3"): ResMap | undefined {
  const ages = settings["ages"] as Record<string, Record<string, unknown>> | undefined;
  return ages?.[slot]?.["cost"] as ResMap | undefined;
}

/** The help lines for the variations this game plays (ages, sailing, islands, settlers, fog, hidden numbers). */
export function variantHelpKeys(settings: Record<string, unknown>): string[] {
  const group = (name: string) => (settings[name] ?? {}) as Record<string, unknown>;
  const ages = group("ages")["enabled"] === true;
  const settlers = group("settlers")["leave_after_setup"] === false;
  const vis = group("visibility");
  const keys: string[] = [];
  if (ages) keys.push("ages");
  if ((group("navigation")["enabled"] === true)) keys.push(ages ? "sailing_ages" : "sailing");
  const islands = (group("board")["islands"] ?? {}) as Record<string, unknown>;
  if (islands["layout"] === "mother" && (islands["dominion_points"] ?? 1) !== 0) keys.push("dominion");
  if (settlers) keys.push("settlers");
  if (vis["map"] && vis["map"] !== "open") keys.push("fog");
  if (vis["hidden_numbers"] === true) keys.push("numbers");
  const party = group("party");
  if (party["enabled"] === true) keys.push(party["loot"] === "shared" ? "party_shared" : "party");
  return keys;
}

/** One way to score in this game: an i18n key under ``hud:help.score`` and its values. */
export interface ScoreLine { key: string; params: Record<string, unknown> }

function deckHas(settings: Record<string, unknown>, deck: string, kinds: string[]): boolean {
  const d = (settings["dev_cards"] as Record<string, unknown> | undefined)?.[deck] as Record<string, unknown> | undefined;
  return kinds.some((k) => typeof d?.[k] === "number" && (d[k] as number) > 0);
}

/** Every way to earn points with this game's settings, in the order a player meets them
 * (buildings, awards, cards, then the variations); sources worth 0 points are left out.
 * Mirrors the engine's scoring (engine/rules/victory.py, longest_road.py, sea_route.py, devcards.py,
 * largest_population.py, dominion.py, ages.py). */
export function scoringLines(settings: Record<string, unknown>): ScoreLine[] {
  const n = (fallback: number, group: string, ...path: string[]) => num(settings, group, ...path) ?? fallback;
  const lines: ScoreLine[] = [];
  const add = (key: string, points: number, params: Record<string, unknown> = {}) => {
    if (points > 0) lines.push({ key, params: { count: points, ...params } });
  };
  const ages = agesOn(settings);
  const tiers = tiersOn(settings);
  add("settlement", n(1, "victory", "building_points", "settlement"));
  add("city", n(2, "victory", "building_points", "city"));
  if (n(4, "pieces", "megacities") > 0) {
    const age = unlockAge(settings, "megacity");
    add(age > 1 ? "megacity_age" : "megacity", n(3, "victory", "building_points", "megacity"), { age: age === 2 ? "II" : "III" });
  }
  add("longest_road", n(2, "victory", "longest_road", "points"), { min: n(5, "victory", "longest_road", "min") });
  const navigation = (settings["navigation"] as Record<string, unknown> | undefined)?.["enabled"] === true;
  if (navigation) {
    add("longest_sea_route", n(1, "victory", "longest_sea_route", "points"), { min: n(5, "victory", "longest_sea_route", "min") });
  }
  const knights = ["knight", "veteran_knight", "elite_knight"];
  if (deckHas(settings, "deck", knights) || (tiers && (deckHas(settings, "deck_tier2", knights) || deckHas(settings, "deck_tier3", knights)))) {
    add("largest_army", n(2, "victory", "largest_army", "points"), { min: n(3, "victory", "largest_army", "min") });
  }
  const vp = ["victory_point"];
  const vpCards = tiers
    ? n(3, "dev_cards", "tier1_vp_cards") > 0 || deckHas(settings, "deck_tier2", vp) || deckHas(settings, "deck_tier3", vp)
    : deckHas(settings, "deck", vp);
  if (vpCards) add("victory_point", n(1, "dev_cards", "victory_point_points"));
  if (settlersStay(settings)) {
    add("largest_population", n(2, "settlers", "largest_population", "points"), { min: n(3, "settlers", "largest_population", "min") });
  }
  const islands = (settings["board"] as Record<string, Record<string, unknown>> | undefined)?.["islands"];
  if (islands?.["layout"] === "mother") add("dominion", n(1, "board", "islands", "dominion_points"));
  if (ages) {
    add("age2", n(0, "ages", "age2", "bonus", "points"));
    add("age3", n(0, "ages", "age3", "bonus", "points"));
  }
  return lines;
}

function stepText(t: TFunction, step: GuideStep, params: Record<string, unknown>, war: () => Record<string, unknown>): string {
  switch (step.key) {
    case "tip": return t(`hud:guide.tips.${step.tip}`, step.tip.startsWith("war_") ? war() : params);
    case "building": return t("hud:guide.building", { kind: t(`hud:build.${step.kind}`).toLowerCase() });
    case "wait_clock": return t("hud:guide.wait_clock");
    default: return t(`hud:guide.${step.key}`, { step: step.step, total: step.total });
  }
}

export function GuidePanel({ store, t, touch, onHelp }: { store: GameStore; t: TFunction; touch: boolean; onHelp(): void }) {
  const [hidden, setHidden] = useState(readHidden);
  const s = store.state;
  const step = s ? guideStep(s, store.seat, store.settings) : null;
  const toggle = (value: boolean) => { setHidden(value); writeHidden(value); };
  if (hidden || !step) {
    return (
      <div class="hud-guide-buttons">
        {step && <button type="button" onClick={() => toggle(false)}>{t("hud:guide.show")}</button>}
        <button type="button" class="help-open" onClick={onHelp} aria-label={t("hud:guide.help")} title={t("hud:guide.help")}>?</button>
      </div>
    );
  }
  const setup = step.key === "setup_settlement" || step.key === "setup_road";
  return (
    <div class="hud-panel hud-guide" role="status" aria-live="polite">
      <header>
        <h2>{t("hud:guide.title")}</h2>
        <button type="button" class="quiet help-open" onClick={onHelp} aria-label={t("hud:guide.help")} title={t("hud:guide.help")}>?</button>
        <button type="button" class="quiet" onClick={() => toggle(true)} aria-label={t("hud:guide.hide")} title={t("hud:guide.hide")}>×</button>
      </header>
      <p>{stepText(t, step, ruleParams(t, store.settings), () => warParams(t, store.settings))}</p>
      {setup && <p class="controls">{t(touch ? "hud:guide.touch" : "hud:guide.keys")}</p>}
    </div>
  );
}

export function HelpDialog({ store, t, touch, helpUrl, onClose }: {
  store: GameStore; t: TFunction; touch: boolean; helpUrl: string; onClose(): void;
}) {
  useEscape(onClose);
  const p = ruleParams(t, store.settings);
  return (
    <Dialog title={t("hud:help.title")} t={t} closeKey="hud:help.close" onClose={onClose}>
      <h3>{t("hud:help.scoring")}</h3>
      <p class="help-goal">{t("hud:help.goal", p)}{num(store.settings, "victory", "time_limit_ms") ? ` ${t("hud:help.timeLimit")}` : ""}</p>
      <ul class="help-rules help-scoring">
        {scoringLines(store.settings).map(({ key, params }) => <li key={key}>{t(`hud:help.score.${key}`, params)}</li>)}
      </ul>
      <h3>{t("hud:help.rules")}</h3>
      <ul class="help-rules">
        {(["dice", "setup", "build", "robber", "trade", "cards"] as const).map((k) => <li key={k}>{t(`hud:help.${k}`, p)}</li>)}
      </ul>
      {variantHelpKeys(store.settings).length > 0 && <>
        <h3>{t("hud:help.variants")}</h3>
        <ul class="help-rules">
          {variantHelpKeys(store.settings).map((k) => <li key={k}>{t(`hud:help.v.${k}`, p)}</li>)}
        </ul>
      </>}
      {warOn(store.settings) && <>
        <h3>{t("hud:war.title")}</h3>
        <WarHelp store={store} t={t} />
      </>}
      <h3>{t("hud:prices.title")}</h3>
      <PriceTable store={store} t={t} />
      <h3>{t("hud:help.controls")}</h3>
      <p>{t(touch ? "hud:help.touch" : "hud:help.keys")}</p>
      <p><a href={helpUrl} target="_blank" rel="noopener">{t("hud:help.full")}</a></p>
    </Dialog>
  );
}
