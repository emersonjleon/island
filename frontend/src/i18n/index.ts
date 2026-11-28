import i18next, { type i18n } from "i18next";

import enCommon from "../locales/en/common.json";
import esCommon from "../locales/es/common.json";
import zhCommon from "../locales/zh/common.json";

export const SUPPORTED_LANGUAGES = ["en", "es", "zh"] as const;
export type Language = (typeof SUPPORTED_LANGUAGES)[number];

/** The page language, as Django set it on <html lang> ("zh-hans" becomes "zh"). */
export function pageLanguage(doc: Document = document): Language {
  const lang = (doc.documentElement.lang || "en").split("-")[0];
  return (SUPPORTED_LANGUAGES as readonly string[]).includes(lang ?? "") ? (lang as Language) : "en";
}

/** Initialise i18next. Frontend packages add their own namespaces with addResourceBundle. */
export async function initI18n(lng: Language): Promise<i18n> {
  await i18next.init({
    lng,
    fallbackLng: "en",
    defaultNS: "common",
    ns: ["common"],
    resources: { en: { common: enCommon }, es: { common: esCommon }, zh: { common: zhCommon } },
    interpolation: { escapeValue: false },
  });
  return i18next;
}


export { userGender, type GenderContext } from "./gender";
