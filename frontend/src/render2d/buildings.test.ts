import { describe, expect, it } from "vitest";

import { peaks, trimColour } from "./buildings";

describe("age pennants", () => {
  it("stand above each kind of building, two on a megacity", () => {
    for (const kind of ["settlement", "city", "megacity"]) {
      const at = peaks(kind, 100, 100, 60);
      expect(at.length).toBe(kind === "megacity" ? 2 : 1);
      for (const [, y] of at) expect(y).toBeLessThan(100);
    }
  });
});

describe("age III flag trim", () => {
  it("is white on coloured flags and grey on a near-white flag", () => {
    expect(trimColour(0xc8372d)).toBe(0xffffff);
    expect(trimColour(0x262626)).toBe(0xffffff);
    expect(trimColour(0xf4f1e8)).not.toBe(0xffffff);
  });
});
