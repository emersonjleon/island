// Party mode: the cards lying on a hex after a roll, drawn as a big glowing medallion in the
// resource's colour with its icon, the number of cards and a ring that empties as time runs out.
import { Container, Graphics, Text } from "pixi.js";

import type { PartyPile, Resource } from "../protocol/types";
import { ICON_DARK, icon } from "./harbor";
import * as P from "./palette";

/** Radius of a pile in hex radii (big: a race is not decided by a missed tap). */
export const PILE_R = 0.36;
/** On screen a pile is never smaller than this radius in pixels (phones zoomed out). */
export const PILE_MIN_PX = 24;

/** The pile's medallion around (0, 0), ``u`` being the hex radius in pixels. */
export function drawPile(pile: PartyPile, u: number, mine: boolean): Container {
  const box = new Container();
  const r = u * PILE_R;
  const res = pile.resource as Resource;
  const colour = P.RESOURCE[res] ?? 0xffffff;
  const g = new Graphics()
    .circle(2, 3, r * 1.05).fill({ color: P.SHADOW, alpha: 0.45 })
    .circle(0, 0, r).fill(0xfff6d8).stroke({ width: 3, color: mine ? 0xffd34d : P.OUTLINE })
    .circle(0, 0, r * 0.8).fill(colour)
    .ellipse(-r * 0.25, -r * 0.38, r * 0.42, r * 0.18).fill({ color: 0xffffff, alpha: 0.3 });
  box.addChild(g);
  const ic = icon(res, r * 1.05, ICON_DARK[res] ?? 0xffffff);
  box.addChild(ic);
  if (pile.cards > 1) {
    const badge = new Graphics().circle(r * 0.72, -r * 0.72, r * 0.42).fill(P.OUTLINE).stroke({ width: 2, color: 0xffffff });
    const t = new Text({ text: `×${pile.cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.46,
      fontWeight: "700", fill: 0xffffff } });
    t.anchor.set(0.5);
    t.position.set(r * 0.72, -r * 0.72);
    box.addChild(badge, t);
  }
  return box;
}

/** The time ring: the share of the pile's life still left, as an arc around it. */
export function drawPileRing(g: Graphics, x: number, y: number, r: number, left: number): void {
  const a0 = -Math.PI / 2;
  g.circle(x, y, r * 1.18).stroke({ width: r * 0.14, color: 0x000000, alpha: 0.25 });
  if (left > 0) {
    g.moveTo(x + Math.cos(a0) * r * 1.18, y + Math.sin(a0) * r * 1.18)
      .arc(x, y, r * 1.18, a0, a0 + Math.PI * 2 * left)
      .stroke({ width: r * 0.14, color: left > 0.3 ? 0xffffff : 0xff6b4a, cap: "round" });
  }
}
