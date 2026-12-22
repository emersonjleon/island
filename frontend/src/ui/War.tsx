// War on the HUD: the War button and its panel (train, attack, defend, how it works), and the
// alert when somebody attacks. Everything here works with taps alone.
import type { TFunction } from "i18next";
import { useState } from "preact/hooks";

import type { BuildKind } from "../protocol/types";
import {
  army, armySize, attackAge, attacksOn, canAttack, conflictNum, siegeOn, trainBlock, trainees, wallSpots, warTargets,
} from "../state/conflict";
import { agePlayer } from "../state/ages";
import { WARNING_HOLD_MS, type GameStore } from "../state/store";
import { Dialog, useEscape } from "./Dialog";
import { CostPips } from "./icons";
import { canAfford, costOf, errorText } from "./model";
import { ageRoman, warHelpKeys, warParams } from "./war";

export interface PieceTarget { kind: string; target: number }

/** War orders the input controller carries out. */
export interface WarControls {
  trainSoldier(): void;
  startAttack(count: number): void;
  startWall(): void;
  callOff(): void;
  showTarget(target: PieceTarget): void;
  defend(target: PieceTarget): void;
}

interface WarProps { store: GameStore; t: TFunction; controls: WarControls }

export function Swords({ size = 18 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <path d="M4 3l12 13M20 3L8 16M13.5 18.5l5-5M5.5 13.5l5 5M16.5 16.5L20 20M7.5 16.5L4 20" fill="none" stroke="currentColor"
            stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  );
}

/** Opens the War panel; always there in a game with war, also before it can start. */
export function WarButton({ store, t, onOpen }: { store: GameStore; t: TFunction; onOpen(): void }) {
  const ready = canAttack(store.settings, store.state, store.seat);
  const count = armySize(store.state, store.seat);
  const age = attackAge(store.settings);
  return (
    <button type="button" class="build war-open" onClick={onOpen} title={t("hud:war.open")}>
      <Swords size={15} />
      <span class="build-name">{t("hud:war.button")}</span>
      {ready ? <span class="badge count-badge" title={t("hud:war.soldiers")}>{count}</span>
        : age !== null && <span class="free-pill">{t("hud:age.short", { n: ageRoman(age) })}</span>}
    </button>
  );
}

export function WarHelp({ store, t }: { store: GameStore; t: TFunction }) {
  const p = warParams(t, store.settings);
  return (
    <ul class="help-rules war-help">
      {warHelpKeys(store.settings).map((k) => <li key={k}><strong>{t(`hud:war.how.${k}.title`)}</strong> {t(`hud:war.how.${k}.text`, p)}</li>)}
    </ul>
  );
}

export function WarDialog({ store, t, controls, onClose }: WarProps & { onClose(): void }) {
  useEscape(onClose);
  const { settings, state, seat } = store;
  const soldiers = army(state, seat);
  const [wanted, setWanted] = useState<number | null>(null);
  const send = Math.min(soldiers.length, wanted ?? soldiers.length);
  const p = warParams(t, settings);
  const hand = seat === null ? undefined : store.player(seat)?.hand;
  const ready = canAttack(settings, state, seat);
  const targets = warTargets(settings, state, store.board, seat);
  const someTarget = targets.vertices.length + targets.edges.length > 0;
  const onOrders = soldiers.some((s) => state?.conflict?.targets?.[String(s.id)]);

  const soldierCost = costOf(settings, "soldier" as BuildKind);
  const noTrain = trainBlock(settings, state, seat);
  const trainWhy = noTrain ? errorText(t, noTrain.code, noTrain.params) : canAfford(hand, soldierCost) ? "" : errorText(t, "conflict.cannot_afford");
  const workers = (state?.settlers ?? []).filter((s) => s.seat === seat && !s.soldier && !state?.conflict?.training?.[String(s.id)]?.soldier).length;
  const lastWorker = !trainWhy && workers === 1 && trainees(state, seat).length === 1;

  const wallCost = costOf(settings, "wall" as BuildKind);
  const walls = wallSpots(settings, state, seat).length;
  const wallWhy = !walls ? t("hud:war.allWalled") : canAfford(hand, wallCost) ? "" : errorText(t, "conflict.wall_cannot_afford");
  const attackWhy = !soldiers.length ? t("hud:war.noSoldiers") : !someTarget ? t("hud:war.noTargets", p) : "";
  const run = (fn: () => void) => () => { onClose(); fn(); };

  return (
    <Dialog title={t("hud:war.title")} t={t} closeKey="hud:war.close" onClose={onClose}>
      {!ready ? (
        <p class="war-wait">{t("hud:war.wait", { ...p, now: ageRoman(agePlayer(state, seat).age) })}</p>
      ) : (
        <div class="war-steps">
          <section>
            <h3>{t("hud:war.train")}</h3>
            <p>{t("hud:war.trainHelp", p)}</p>
            <div class="war-row">
              <span class="war-count">{t("hud:war.army", { count: armySize(state, seat), max: conflictNum(settings, "army_max", 8) })}</span>
              <button type="button" class="primary war-train" disabled={!!trainWhy} onClick={run(() => controls.trainSoldier())}>
                {t("hud:war.trainNow")} <CostPips cost={soldierCost} />
              </button>
            </div>
            {trainWhy && <p class="trade-why">{trainWhy}</p>}
            {lastWorker && <p class="trade-why">{t("hud:war.lastSettler")}</p>}
          </section>
          <section>
            <h3>{t("hud:war.attack")}</h3>
            <p>{t(siegeOn(settings) ? "hud:war.attackHelpWar" : "hud:war.attackHelpRaid")}</p>
            <div class="war-row">
              {soldiers.length > 1 && (
                <span class="war-send">
                  <button type="button" aria-label={t("hud:war.fewer")} disabled={send <= 1} onClick={() => setWanted(send - 1)}>−</button>
                  <span>{t("hud:war.send", { count: send })}</span>
                  <button type="button" aria-label={t("hud:war.more")} disabled={send >= soldiers.length} onClick={() => setWanted(send + 1)}>+</button>
                </span>
              )}
              {onOrders && <button type="button" class="war-calloff" onClick={run(() => controls.callOff())}>{t("hud:war.callOff")}</button>}
              <button type="button" class="primary war-attack" disabled={!!attackWhy} onClick={run(() => controls.startAttack(send))}>
                {t("hud:war.pick")}
              </button>
            </div>
            {attackWhy && <p class="trade-why">{attackWhy}</p>}
          </section>
          {siegeOn(settings) && (
            <section>
              <h3>{t("hud:war.defend")}</h3>
              <p>{t("hud:war.wallHelp", p)}</p>
              <div class="war-row start">
                <button type="button" class="primary war-wall" disabled={!!wallWhy} onClick={run(() => controls.startWall())}>
                  {t("hud:war.wallNow")} <CostPips cost={wallCost} />
                </button>
              </div>
              {wallWhy && <p class="trade-why">{wallWhy}</p>}
            </section>
          )}
        </div>
      )}
      <details class="war-how" open={!ready}>
        <summary>{t("hud:war.howTitle")}</summary>
        <WarHelp store={store} t={t} />
      </details>
    </Dialog>
  );
}

/** Somebody's soldiers are coming: who, to what and when, with a button to see it and one to defend it. */
export function AttackAlert({ store, t, controls, now }: WarProps & { now: number }) {
  const attacks = attacksOn(store.state, store.seat, now, WARNING_HOLD_MS);
  const a = attacks[0];
  if (!a || store.state?.phase === "finished") return null;
  const secs = Math.ceil((a.arrive - now) / 1000);
  const edge = a.kind === "road" || a.kind === "route";
  const piece = edge ? a.kind : store.state!.buildings.find((b) => b.vertex === a.target)?.kind ?? "settlement";
  const params = { who: store.player(a.by)?.name ?? "?", what: t(`hud:kind.${piece}`), secs };
  return (
    <div class="hud-attack" role="alert">
      <Swords />
      <span class="attack-text">
        <strong>{t(secs > 0 ? "hud:war.alert" : "hud:war.alertNow", params)}</strong>
        {attacks.length > 1 && <small>{t("hud:war.alertMore", { count: attacks.length - 1 })}</small>}
      </span>
      <button type="button" class="attack-show" onClick={() => controls.showTarget(a)}>{t("hud:war.show")}</button>
      {army(store.state, store.seat).length > 0
        && <button type="button" class="primary attack-defend" onClick={() => controls.defend(a)}>{t("hud:war.defendNow")}</button>}
    </div>
  );
}
