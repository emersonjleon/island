import i18next from "i18next";
import { describe, expect, it } from "vitest";

import esEvents from "../locales/es/events.json";
import esHud from "../locales/es/hud.json";
import { userGender } from "./gender";

function doc(gender?: string): Document {
  return { documentElement: { dataset: gender === undefined ? {} : { gender } } } as unknown as Document;
}

describe("userGender", () => {
  it("maps Django's codes to i18next contexts", () => {
    expect(userGender(doc("m"))).toBe("male");
    expect(userGender(doc("f"))).toBe("female");
    expect(userGender(doc(""))).toBeUndefined();
    expect(userGender(doc())).toBeUndefined();
    expect(userGender(undefined)).toBeUndefined();
  });

  it("picks the gendered Spanish text and falls back to the neutral one", async () => {
    const i = i18next.createInstance();
    await i.init({ lng: "es", resources: { es: { events: esEvents, hud: esHud } }, interpolation: { escapeValue: false } });
    expect(i.t("events:game_over_you", { context: userGender(doc("f")) })).toBe("¡Ganaste la partida, campeona!");
    expect(i.t("events:game_over_you", { context: userGender(doc("m")) })).toBe("¡Ganaste la partida, campeón!");
    expect(i.t("events:game_over_you", { context: userGender(doc()) })).toBe("Ganaste la partida");
    expect(i.t("hud:over.youWin", { context: userGender(doc("f")) })).toBe("¡Has ganado, campeona!");
    // A key without gendered forms ignores the context.
    expect(i.t("events:game_over_none", { context: "female" })).toBe("La partida terminó sin ganador");
  });
});
