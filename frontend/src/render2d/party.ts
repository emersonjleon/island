// Party mode: the cards lying on a hex after a roll. Each pile is a festive medallion: a
// spinning sunburst behind it, a confetti rim, the resource's colour and icon, a striped
// party hat on top and a "×n" badge. It pops in with a bounce, bobs while it waits, and a
// ring shows the time it has left. When someone grabs it, confetti bursts in their colour.
import { Container, Graphics, Text } from "pixi.js";

import type { PartyPile, Resource } from "../protocol/types";
import { ICON_DARK, icon } from "./harbor";
import * as P from "./palette";

/** Radius of a pile in hex radii (big: a race is not decided by a missed tap). */
export const PILE_R = 0.36;
/** On screen a pile is never smaller than this radius in pixels (phones zoomed out). */
export const PILE_MIN_PX = 24;
/** How long a pile takes to pop in, and how long a burst of confetti lasts (ms). */
export const POP_MS = 420;
export const BURST_MS = 1100;

const CONFETTI = [0xff4f81, 0xffc93c, 0x3ec7e0, 0x7bd84a, 0xb57bff, 0xff8a3d];
const GOLD = 0xffd34d;

export interface PileSprite {
  box: Container;
  /** Rotated every frame. */
  rays: Graphics;
  /** Popped, bobbed and scaled every frame. */
  body: Container;
}

function sunburst(r: number, colour: number): Graphics {
  const g = new Graphics();
  const n = 12;
  for (let i = 0; i < n; i++) {
    const a = (Math.PI * 2 * i) / n;
    const b = a + Math.PI / n;
    g.poly([0, 0, Math.cos(a) * r * 1.75, Math.sin(a) * r * 1.75, Math.cos(b) * r * 1.75, Math.sin(b) * r * 1.75])
      .fill({ color: i % 2 ? colour : 0xffffff, alpha: i % 2 ? 0.45 : 0.55 });
  }
  return g;
}

function partyHat(r: number): Graphics {
  const g = new Graphics();
  const top = -r * 1.75;
  const base = -r * 0.82;
  const w = r * 0.42;
  g.poly([-w, base, w, base, r * 0.08, top]).fill(0xff4f81).stroke({ width: 2, color: P.OUTLINE, join: "round" });
  // stripes
  for (const t of [0.3, 0.62]) {
    const y = base + (top - base) * t;
    const half = w * (1 - t);
    g.moveTo(-half + r * 0.08 * t, y).lineTo(half + r * 0.08 * t, y).stroke({ width: r * 0.12, color: GOLD });
  }
  g.circle(r * 0.08, top, r * 0.16).fill(0x3ec7e0).stroke({ width: 1.5, color: P.OUTLINE });
  return g;
}

/** The pile's sprite, centred on (0, 0); ``u`` is the hex radius in pixels. */
export function drawPile(pile: PartyPile, u: number, mine: boolean): PileSprite {
  const box = new Container();
  const r = u * PILE_R;
  const res = pile.resource as Resource;
  const colour = P.RESOURCE[res] ?? 0xffffff;
  const rays = sunburst(r, mine ? GOLD : colour);
  const body = new Container();
  const g = new Graphics()
    .ellipse(3, r * 1.05, r * 0.9, r * 0.25).fill({ color: P.SHADOW, alpha: 0.4 })
    .circle(0, 0, r).fill(0xfff6d8).stroke({ width: 3, color: mine ? GOLD : P.OUTLINE });
  // confetti rim
  for (let i = 0; i < 14; i++) {
    const a = (Math.PI * 2 * i) / 14;
    g.circle(Math.cos(a) * r * 0.9, Math.sin(a) * r * 0.9, r * 0.075).fill(CONFETTI[i % CONFETTI.length]!);
  }
  g.circle(0, 0, r * 0.76).fill(colour)
    .ellipse(-r * 0.22, -r * 0.34, r * 0.4, r * 0.16).fill({ color: 0xffffff, alpha: 0.35 });
  body.addChild(g, partyHat(r));
  body.addChild(icon(res, r * 1.0, ICON_DARK[res] ?? 0xffffff));
  if (pile.cards > 1) {
    const bx = r * 0.78;
    const by = r * 0.62;
    const badge = new Graphics().circle(bx, by, r * 0.42).fill(0xff4f81).stroke({ width: 2.5, color: 0xffffff });
    const t = new Text({ text: `×${pile.cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.48,
      fontWeight: "800", fill: 0xffffff } });
    t.anchor.set(0.5);
    t.position.set(bx, by);
    body.addChild(badge, t);
  }
  box.addChild(rays, body);
  return { box, rays, body };
}

/** Pop-in with an overshoot, then a gentle bob and a slowly turning sunburst. */
export function animatePile(s: PileSprite, now: number, born: number, scale: number, r: number): void {
  const t = Math.max(0, Math.min(1, (now - born) / POP_MS));
  // easeOutBack: overshoots a little, then settles
  const c = 2.2;
  const pop = t >= 1 ? 1 : 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2;
  s.box.scale.set(scale * Math.max(0.05, pop));
  s.body.y = -Math.abs(Math.sin(now / 220)) * r * 0.12;
  s.body.rotation = Math.sin(now / 300) * 0.06;
  s.rays.rotation = now / 900;
}

/** The time ring: the share of the pile's life still left, in confetti colours. */
export function drawPileRing(g: Graphics, x: number, y: number, r: number, left: number): void {
  const a0 = -Math.PI / 2;
  const R = r * 1.22;
  g.circle(x, y, R).stroke({ width: r * 0.16, color: 0x000000, alpha: 0.25 });
  if (left <= 0) return;
  const parts = 24;
  const end = Math.PI * 2 * left;
  for (let i = 0; i < parts; i++) {
    const s = (Math.PI * 2 * i) / parts;
    if (s >= end) break;
    const e = Math.min(end, s + (Math.PI * 2) / parts);
    g.moveTo(x + Math.cos(a0 + s) * R, y + Math.sin(a0 + s) * R).arc(x, y, R, a0 + s, a0 + e)
      .stroke({ width: r * 0.16, color: left > 0.3 ? CONFETTI[i % CONFETTI.length]! : 0xff4f4f });
  }
}

/** Confetti flying out of a grabbed pile, with "+n" rising in the taker's colour. */
export class ConfettiBurst {
  private bits: { x: number; y: number; vx: number; vy: number; c: number; w: number; spin: number }[] = [];
  readonly label: Text;

  constructor(readonly x: number, readonly y: number, readonly start: number, r: number, colour: number, cards: number) {
    for (let i = 0; i < 26; i++) {
      const a = (Math.PI * 2 * i) / 26 + (i % 3) * 0.2;
      const v = r * (2.2 + (i % 5) * 0.45);
      this.bits.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - r * 1.6,
        c: i % 4 === 0 ? colour : CONFETTI[i % CONFETTI.length]!, w: r * (0.1 + (i % 3) * 0.04), spin: (i % 7) - 3 });
    }
    this.label = new Text({ text: `+${cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.95,
      fontWeight: "900", fill: colour, stroke: { color: 0xffffff, width: r * 0.14 } } });
    this.label.anchor.set(0.5);
  }

  /** Draw at ``now``; false once it is over. */
  draw(g: Graphics, now: number, r: number): boolean {
    const t = (now - this.start) / BURST_MS;
    if (t >= 1) return false;
    const s = t * (BURST_MS / 1000);
    const alpha = 1 - t * t;
    for (const b of this.bits) {
      const px = b.x + b.vx * s;
      const py = b.y + b.vy * s + r * 6 * s * s;
      const a = b.spin * s * 4;
      const dx = Math.cos(a) * b.w;
      const dy = Math.sin(a) * b.w * 0.5;
      g.poly([px - dx, py - dy - b.w * 0.4, px + dx, py + dy - b.w * 0.4, px + dx, py + dy + b.w * 0.4,
        px - dx, py - dy + b.w * 0.4]).fill({ color: b.c, alpha });
    }
    this.label.position.set(this.x, this.y - r * (0.6 + 2.2 * t));
    this.label.alpha = alpha;
    this.label.scale.set(0.8 + 0.5 * Math.min(1, t * 4));
    return true;
  }
}
