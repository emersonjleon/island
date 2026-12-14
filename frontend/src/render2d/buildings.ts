// Settlements, cities and megacities, drawn as small buildings in the owner's colour:
// a cottage, a town hall with a tower, and a walled city with three towers and a
// gold dome. Walls carry the player colour, roofs a darker shade of it, so pieces stay
// easy to tell apart at a glance. ``alpha`` below 1 draws a piece under construction.
// The megacity dome is a deep antique gold, shaded on the right with a highlight and a
// glint on the left, so it reads as metal and stands out on the yellow wheat fields.
// With ages on, the owner's age shows as a pennant on the highest roof: cream in
// Age II; in Age III a longer swallowtail in the owner's colour with a white stripe,
// a white hoist edge and a gold finial (none in Age I).
// Fishing boats (drawBoat) carry sails in the owner's colour and the same flags at the
// masthead, plus a short linen pennant in Age I, so every boat shows its owner's age.
import type { Graphics } from "pixi.js";

import * as P from "./palette";

const WINDOW = 0xffe9a3;
const GOLD = 0xb5801c;
const GOLD_DARK = 0x5e3f0a;
const GOLD_LIGHT = 0xf6d67e;
const GLINT = 0xfffbea;
const WHITE = 0xffffff;
const PENNANT_I = 0xc9b48a;
const PENNANT_II = 0xfaf3dc;
const POLE = 0x4a3a22;

/** Multiply each channel by ``f`` (f < 1 darkens, f > 1 lightens towards white). */
export function shade(colour: number, f: number): number {
  const ch = (shift: number) => {
    const v = (colour >> shift) & 0xff;
    return Math.max(0, Math.min(255, Math.round(f <= 1 ? v * f : v + (255 - v) * (f - 1))));
  };
  return (ch(16) << 16) | (ch(8) << 8) | ch(0);
}

class Pen {
  constructor(private g: Graphics, private alpha: number, private line: number) {}

  /** A wall from the ground line ``y0`` up, with its right half in shade. */
  wall(x0: number, y0: number, w: number, h: number, fill: number): void {
    this.g.rect(x0, y0 - h, w, h).fill({ color: fill, alpha: this.alpha })
      .stroke({ width: this.line, color: P.OUTLINE, alpha: this.alpha, join: "round" });
    this.g.rect(x0 + w * 0.55, y0 - h, w * 0.45, h).fill({ color: 0x000000, alpha: 0.16 * this.alpha });
  }

  /** A pitched roof sitting on a wall whose top edge is at ``yTop``. */
  roof(x0: number, yTop: number, w: number, rise: number, over: number, fill: number): void {
    const mid = x0 + w / 2;
    this.g.poly([x0 - over, yTop, mid, yTop - rise, x0 + w + over, yTop]).fill({ color: fill, alpha: this.alpha })
      .stroke({ width: this.line, color: P.OUTLINE, alpha: this.alpha, join: "round" });
    this.g.poly([mid, yTop - rise, x0 + w + over, yTop, mid, yTop]).fill({ color: 0x000000, alpha: 0.18 * this.alpha });
  }

  rect(x: number, y: number, w: number, h: number, fill: number, outlined = false): void {
    this.g.rect(x, y, w, h).fill({ color: fill, alpha: this.alpha });
    if (outlined) this.g.stroke({ width: this.line * 0.7, color: P.OUTLINE, alpha: this.alpha });
  }

  /** A door with a round top. */
  door(x: number, y0: number, w: number, h: number): void {
    this.g.roundRect(x - w / 2, y0 - h, w, h + w / 2, w / 2).fill({ color: P.OUTLINE, alpha: 0.85 * this.alpha });
  }

  circle(x: number, y: number, r: number, fill: number, edge: number): void {
    this.g.circle(x, y, r).fill({ color: fill, alpha: this.alpha }).stroke({ width: this.line * 0.8, color: edge, alpha: this.alpha });
  }

  shadow(x: number, y: number, rx: number, ry: number): void {
    this.g.ellipse(x, y, rx, ry).fill({ color: P.SHADOW, alpha: 0.35 * this.alpha });
  }

  /** A filled shape with no outline; ``a`` scales the piece's alpha. */
  fill(points: number[], fill: number, a = 1): void {
    this.g.poly(points).fill({ color: fill, alpha: a * this.alpha });
  }

  dot(x: number, y: number, r: number, fill: number, a = 1): void {
    this.g.circle(x, y, r).fill({ color: fill, alpha: a * this.alpha });
  }

  poly(points: number[], fill: number, edge: number): void {
    this.g.poly(points).fill({ color: fill, alpha: this.alpha })
      .stroke({ width: this.line * 0.8, color: edge, alpha: this.alpha, join: "round" });
  }
}

/** Draw one building centred on its vertex at (x, y) pixels; ``u`` is the hex radius in pixels. */
export function drawBuilding(g: Graphics, kind: string, x: number, y: number, u: number, colour: number, alpha: number,
                             age = 1): void {
  const pen = new Pen(g, alpha, Math.max(1.2, u * 0.028));
  const roof = shade(colour, 0.62);
  if (kind === "settlement") settlement(pen, x, y, u * 0.17, colour, roof);
  else if (kind === "city") city(pen, x, y, u * 0.19, colour, roof);
  else megacity(pen, x, y, u * 0.2, colour, roof);
  if (age >= 2) for (const [px, py] of peaks(kind, x, y, u)) pennant(pen, px, py, u * 0.17, age, colour);
}

/** Where the pennants stand: the top of the highest roof(s) of each kind. */
export function peaks(kind: string, x: number, y: number, u: number): [number, number][] {
  if (kind === "settlement") {
    const s = u * 0.17;
    return [[x, y + s * 0.95 - s * 2.1]];
  }
  if (kind === "city") {
    const s = u * 0.19;
    return [[x + s * 0.725, y + s * 0.95 - s * 3.1]];
  }
  const s = u * 0.2;
  return [-1, 1].map((side): [number, number] => [x + side * s * 1.25, y + s - s * 2.95]);
}

/** Perceived brightness of a colour, 0..255. */
export function brightness(colour: number): number {
  return Math.round((((colour >> 16) & 0xff) * 299 + ((colour >> 8) & 0xff) * 587 + (colour & 0xff) * 114) / 1000);
}

/** White details for the Age III flag, or a cool grey when the flag itself is near white. */
export function trimColour(colour: number): number {
  return brightness(colour) > 215 ? 0x8a8f96 : WHITE;
}

/** A pole with a flag blowing right; Age III is longer, in the owner's colour, with white trim. */
function pennant(pen: Pen, x: number, y: number, s: number, age: number, colour: number): void {
  const pole = s * (age >= 3 ? 1.3 : 1.0);
  pen.rect(x - s * 0.05, y - pole, s * 0.1, pole, POLE);
  const top = y - pole;
  if (age < 3) {
    const len = s * (age < 2 ? 0.6 : 0.8);
    const h = s * (age < 2 ? 0.32 : 0.42);
    pen.poly([x + s * 0.05, top, x + len, top + h / 2, x + s * 0.05, top + h], age < 2 ? PENNANT_I : PENNANT_II, POLE);
    return;
  }
  const x0 = x + s * 0.05;
  const len = s * 1.15;
  const h = s * 0.5;
  const notch = x0 + len * 0.72;
  const trim = trimColour(colour);
  pen.poly([x0, top, x0 + len, top + h * 0.06, notch, top + h / 2, x0 + len, top + h * 0.94, x0, top + h], colour, P.OUTLINE);
  // A white band along the middle, ending at the notch, and a white hoist edge.
  const band = h * 0.13;
  pen.fill([x0, top + h / 2 - band, notch - len * 0.06, top + h / 2 - band, notch, top + h / 2,
            notch - len * 0.06, top + h / 2 + band, x0, top + h / 2 + band], trim);
  pen.fill([x0, top + h * 0.04, x0 + s * 0.1, top + h * 0.05, x0 + s * 0.1, top + h * 0.95, x0, top + h * 0.96], trim);
  // A gold finial on the pole.
  pen.circle(x, top - s * 0.1, s * 0.08, GOLD, GOLD_DARK);
  pen.dot(x - s * 0.025, top - s * 0.125, s * 0.028, GLINT);
}

/** Points along an ellipse arc around (cx, cy), angles in degrees, 0 = right, 90 = up. */
function arc(cx: number, cy: number, rx: number, ry: number, from: number, to: number, steps = 14): number[] {
  const pts: number[] = [];
  for (let i = 0; i <= steps; i++) {
    const a = ((from + ((to - from) * i) / steps) * Math.PI) / 180;
    pts.push(cx + Math.cos(a) * rx, cy - Math.sin(a) * ry);
  }
  return pts;
}

/** A gold dome on a drum, with shade, a highlight crescent and a glint. */
function dome(pen: Pen, x: number, base: number, s: number): number {
  const drum = s * 0.18;
  pen.wall(x - s * 0.7, base, s * 1.4, drum, GOLD);
  const cy = base - drum;
  const rx = s * 0.72;
  const ry = s * 0.9;
  pen.poly(arc(x, cy, rx, ry, 0, 180, 24), GOLD, GOLD_DARK);
  // Shade on the right, a deeper band at the foot.
  pen.fill([...arc(x, cy, rx, ry, 0, 90, 12), ...arc(x, cy, rx * 0.35, ry, 90, 0, 8)], 0x000000, 0.22);
  pen.fill([...arc(x, cy, rx, ry, 0, 180, 24), ...arc(x, cy, rx, ry * 0.86, 180, 0, 24)], 0x000000, 0.18);
  // The highlight crescent on the upper left and a white glint.
  pen.fill([...arc(x, cy, rx * 0.86, ry * 0.88, 100, 165, 12), ...arc(x - rx * 0.12, cy, rx * 0.6, ry * 0.68, 165, 100, 12)], GOLD_LIGHT, 0.85);
  pen.dot(x - rx * 0.42, cy - ry * 0.62, s * 0.075, GLINT, 0.95);
  pen.dot(x - rx * 0.62, cy - ry * 0.3, s * 0.035, GLINT, 0.8);
  return cy - ry;
}

function settlement(pen: Pen, x: number, y: number, s: number, wall: number, roof: number): void {
  const ground = y + s * 0.95;
  pen.shadow(x + s * 0.15, ground, s * 1.35, s * 0.32);
  pen.rect(x + s * 0.35, y - s * 1.15, s * 0.32, s * 0.8, roof, true); // chimney
  pen.wall(x - s * 0.9, ground, s * 1.8, s * 1.15, wall);
  pen.roof(x - s * 0.9, ground - s * 1.15, s * 1.8, s * 0.95, s * 0.22, roof);
  pen.door(x - s * 0.35, ground - s * 0.14, s * 0.42, s * 0.5);
  pen.rect(x + s * 0.2, ground - s * 0.82, s * 0.42, s * 0.4, WINDOW, true);
}

function city(pen: Pen, x: number, y: number, s: number, wall: number, roof: number): void {
  const ground = y + s * 0.95;
  pen.shadow(x + s * 0.15, ground, s * 1.9, s * 0.38);
  // The tower stands behind the hall.
  pen.wall(x + s * 0.15, ground, s * 1.15, s * 2.1, wall);
  pen.roof(x + s * 0.15, ground - s * 2.1, s * 1.15, s * 1.0, s * 0.18, roof);
  pen.rect(x + s * 0.52, ground - s * 1.8, s * 0.4, s * 0.45, WINDOW, true);
  pen.rect(x + s * 0.52, ground - s * 1.05, s * 0.4, s * 0.45, WINDOW, true);
  // The hall.
  pen.wall(x - s * 1.5, ground, s * 1.85, s * 1.1, wall);
  pen.roof(x - s * 1.5, ground - s * 1.1, s * 1.85, s * 0.8, s * 0.18, roof);
  pen.door(x - s * 0.95, ground - s * 0.13, s * 0.42, s * 0.5);
  pen.rect(x - s * 0.45, ground - s * 0.8, s * 0.4, s * 0.38, WINDOW, true);
}

function megacity(pen: Pen, x: number, y: number, s: number, wall: number, roof: number): void {
  const ground = y + s * 1.0;
  pen.shadow(x + s * 0.2, ground, s * 2.3, s * 0.45);
  // Two side towers with pointed roofs.
  for (const side of [-1, 1]) {
    const x0 = x + side * s * 1.25 - s * 0.5;
    pen.wall(x0, ground, s, s * 2.0, wall);
    pen.roof(x0, ground - s * 2.0, s, s * 0.95, s * 0.16, roof);
    pen.rect(x0 + s * 0.32, ground - s * 1.7, s * 0.36, s * 0.42, WINDOW, true);
  }
  // The keep, with a gold dome and spire.
  pen.wall(x - s * 0.65, ground, s * 1.3, s * 2.7, shade(wall, 1.12));
  const peak = dome(pen, x, ground - s * 2.7, s * 0.95);
  pen.rect(x - s * 0.05, peak - s * 0.42, s * 0.1, s * 0.44, GOLD_DARK);
  pen.circle(x, peak - s * 0.48, s * 0.13, GOLD, GOLD_DARK);
  pen.dot(x - s * 0.04, peak - s * 0.52, s * 0.04, GLINT);
  pen.rect(x - s * 0.2, ground - s * 2.35, s * 0.4, s * 0.5, WINDOW, true);
  pen.rect(x - s * 0.2, ground - s * 1.6, s * 0.4, s * 0.5, WINDOW, true);
  // The curtain wall in front, with battlements and a gate.
  const half = s * 1.95;
  pen.wall(x - half, ground, half * 2, s * 0.95, shade(wall, 0.9));
  const teeth = 7;
  const tw = (half * 2) / (teeth * 2 - 1);
  for (let i = 0; i < teeth; i++) pen.rect(x - half + i * 2 * tw, ground - s * 0.95 - tw * 0.8, tw, tw * 0.8, shade(wall, 0.9), true);
  pen.door(x, ground - s * 0.16, s * 0.55, s * 0.5);
}

export interface BoatLook {
  /** The owner's colour: both sails. */
  colour: number;
  /** The owner's age: the flag at the masthead (1 = Colonists, 2 = Sea, 3 = Golden). */
  age: number;
  alpha: number;
  /** 1: bow to the right, -1: bow to the left (the way it sails). */
  facing: number;
  /** Colours of the settlers aboard, drawn as small heads on deck. */
  passengers?: number[];
}

/** A fishing boat centred on (x, y) pixels, ``u`` the hex radius: a wooden hull with a raised
 * bow, a mainsail and a jib in the owner's colour, and the owner's age flag on the mast. */
export function drawBoat(g: Graphics, x: number, y: number, u: number, look: BoatLook): void {
  const s = u * 0.125;
  const f = look.facing < 0 ? -1 : 1;
  const pen = new Pen(g, look.alpha, Math.max(1.1, u * 0.024));
  const m = (pts: number[]) => pts.map((v, i) => (i % 2 === 0 ? x + f * v * s : y + v * s));
  // Water: a soft ring and a wake behind the stern.
  g.ellipse(x, y + s * 1.15, s * 2.4, s * 0.6).fill({ color: P.ROUTE_WATER, alpha: 0.45 * look.alpha });
  pen.fill(m([-2.6, 0.95, -1.6, 0.85, -1.6, 1.3, -2.9, 1.2]), 0xffffff, 0.35);
  // Hull, with a gunwale plank and a dark keel line.
  pen.poly(m([-2.0, -0.05, 2.25, -0.45, 1.45, 1.15, -1.5, 1.15]), P.PIER, P.PIER_DARK);
  pen.fill(m([-1.95, 0.05, 2.1, -0.32, 2.0, -0.05, -1.85, 0.3]), P.PIER_LIGHT);
  pen.fill(m([-1.4, 0.95, 1.5, 0.95, 1.42, 1.13, -1.48, 1.13]), P.PIER_DARK, 0.7);
  // Mast.
  const mast = 0.15;
  pen.rect(x + f * mast * s - s * 0.09, y - s * 3.1, s * 0.18, s * 3.1, P.PIER_DARK);
  // Mainsail (aft of the mast) and jib (forward), with a light belly on each.
  const sail = look.colour;
  pen.poly(m([mast - 0.12, -2.85, mast - 0.12, -0.3, -1.85, -0.3]), sail, P.OUTLINE);
  pen.fill(m([mast - 0.3, -2.3, mast - 0.3, -0.5, -0.9, -0.5]), 0xffffff, 0.22);
  pen.poly(m([mast + 0.18, -2.55, mast + 0.18, -0.45, 1.75, -0.45]), shade(sail, 1.3), P.OUTLINE);
  // Settlers aboard: heads along the deck between the stern and the mast.
  (look.passengers ?? []).slice(0, 4).forEach((c, i) => {
    const px = x + f * (-1.25 + i * 0.55) * s;
    pen.circle(px, y - s * 0.32, s * 0.36, c, P.OUTLINE);
  });
  // The age flag on top of the mast (always blowing downwind, to the right).
  pennant(pen, x + f * mast * s, y - s * 3.05, s * 2.1, look.age, look.colour);
}
