/** i18next context for texts that change with the player's gender ("_male" / "_female" keys). */
export type GenderContext = "male" | "female";

/**
 * The signed-in player's form of address, as Django set it on <html data-gender> ("m" or "f").
 * Pass it as `{ context: userGender() }`: i18next then uses `key_male` / `key_female` when the
 * catalogue has them and the plain (neutral) key otherwise.
 */
export function userGender(doc: Document | undefined = typeof document === "undefined" ? undefined : document): GenderContext | undefined {
  const code = doc?.documentElement.dataset.gender;
  return code === "m" ? "male" : code === "f" ? "female" : undefined;
}
