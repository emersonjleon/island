// Create-game form: live summaries of each game type for the chosen table size,
// and the custom rules (shown only for the Custom type).

export type KnobValue = number | boolean;
export type Values = Record<string, KnobValue>;

export interface IslandMap { label: string; islets: number; islands?: number; islet_hexes: number; navigation: boolean }

export interface PresetsData {
  presets: Record<string, { players: number; label?: string; map?: string; values: Record<string, Values> }>;
  stats: { label: string; knobs: string[] }[];
  custom: string;
  /** Maps every game type may choose; islets turn sea routes on. */
  maps?: Record<string, IslandMap>;
  /** The form field that edits each summary value in Custom (a quick rule or ``s:<setting>``). */
  fields?: Record<string, string>;
}

/** A field as the form reports it: a checkbox state, or the text typed (maybe blank). */
export type FieldReading = boolean | string | undefined;

/** A yes/no setting read from a select: "1"/"0", or a choice where only "open" means no
 * (the hidden island); blank keeps the base value. */
function boolOf(text: string, fallback: boolean): boolean {
  if (text === "") return fallback;
  if (text === "1") return true;
  return text !== "0" && text !== "open";
}

/** The custom game's values: what the host typed, else the base (Classic) value. */
export function customValues(base: Values, read: (name: string) => FieldReading): Values {
  const out: Values = {};
  for (const [name, fallback] of Object.entries(base)) {
    const reading = read(name);
    if (typeof fallback === "boolean") {
      if (typeof reading === "boolean") out[name] = reading;
      else out[name] = boolOf((reading ?? "").trim(), fallback);
    } else {
      const text = typeof reading === "string" ? reading.trim() : "";
      out[name] = /^\d+$/.test(text) ? Number(text) : fallback;
    }
  }
  return out;
}

/** The values of ``preset`` for ``players`` on the chosen map, or null when the data has none.
 * The custom type starts from ``base``, the game type chosen before it; only it reads
 * the other fields. */
export function presetValues(
  data: PresetsData, preset: string, players: number, read: (name: string) => FieldReading,
  base: string = "classic",
): Values | null {
  const isCustom = preset === data.custom;
  const values = data.presets[isCustom ? base : preset]?.values[String(players)];
  if (!values) return null;
  if (!isCustom) {
    // Another game type takes only the map: a size typed for Custom does not count.
    return withMap(data, values, values, (name) => (name === "land_hexes" ? "" : read(name)));
  }
  const field = (name: string) => read(data.fields?.[name] ?? name);
  return withMap(data, customValues(values, field), values, read);
}

/** A game's values with the chosen map: its islets and sea routes, and (with the island
 * size left blank) its islets added to the base type's starting island. */
export function withMap(data: PresetsData, values: Values, base: Values, read: (name: string) => FieldReading): Values {
  const chosen = read("map");
  const map = typeof chosen === "string" ? data.maps?.[chosen] : undefined;
  if (!map || (map.islets === base.islets && (map.islands ?? 0) === (base.archipelago ?? 0))) return values;
  const out: Values = { ...values, islets: map.islets, archipelago: map.islands ?? 0, navigation: map.navigation };
  const size = read("land_hexes");
  if (!(typeof size === "string" && /^\d+$/.test(size.trim())) && typeof base.main_hexes === "number") {
    out.land_hexes = base.main_hexes + map.islet_hexes;
  }
  return out;
}

/** One summary line: the knobs' values joined with " / ", booleans as yes/no words. */
export function formatStat(values: Values, knobs: string[], yes: string, no: string): string {
  return knobs
    .map((k) => {
      const v = values[k];
      if (typeof v === "boolean") return v ? yes : no;
      return v === undefined ? "?" : String(v);
    })
    .join(" / ");
}

/** Placeholders of the "all settings" inputs for each base game type, by input name. */
export interface EditorData {
  placeholders: Record<string, Record<string, string>>;
}

/** The text of a select's "keep" option: the base type's choice in brackets. */
export function keepText(options: { value: string; text: string }[], base: string | undefined): string {
  const chosen = options.find((o) => o.value !== "" && o.value === base);
  return chosen ? `(${chosen.text})` : "–";
}

function fillEditor(form: HTMLFormElement, placeholders: Record<string, string> | undefined): void {
  if (!placeholders) return;
  for (const el of form.querySelectorAll<HTMLInputElement | HTMLSelectElement>("[data-setting]")) {
    const base = placeholders[el.name];
    if (el instanceof HTMLSelectElement) {
      const keep = el.options[0];
      if (keep) keep.text = keepText([...el.options].map((o) => ({ value: o.value, text: o.text })), base);
    } else if (base !== undefined) {
      el.placeholder = base;
    }
  }
}

export function initCreateForm(form: HTMLFormElement, data: PresetsData, editor?: EditorData): void {
  const players = form.elements.namedItem("max_players") as HTMLSelectElement | null;
  const stats = form.querySelector<HTMLElement>("#preset-stats");
  if (!players) return;
  form.classList.add("js");
  const yes = stats?.dataset.yes ?? "yes";
  const no = stats?.dataset.no ?? "no";

  const read = (name: string): FieldReading => {
    const el = form.elements.namedItem(name);
    if (el instanceof HTMLSelectElement) return el.value;
    if (!(el instanceof HTMLInputElement)) return undefined;
    return el.type === "checkbox" ? el.checked : el.value;
  };
  const chosen = (): string =>
    form.querySelector<HTMLInputElement>('input[name="preset"]:checked')?.value ?? "classic";
  const baseField = form.elements.namedItem("base");
  const base = (): string => (baseField instanceof HTMLInputElement && baseField.value) || "classic";
  const baseLabel = form.querySelector<HTMLElement>("[data-base-label]");
  const mapNode = form.elements.namedItem("map");
  const mapField = mapNode instanceof HTMLSelectElement ? mapNode : null;

  const fill = (root: ParentNode, values: Values) => {
    for (const el of root.querySelectorAll<HTMLElement>("[data-knobs]")) {
      el.textContent = formatStat(values, (el.dataset.knobs ?? "").split(" "), yes, no);
    }
  };

  const render = () => {
    const preset = chosen();
    const count = Number(players.value);
    form.dataset.preset = preset;
    for (const card of form.querySelectorAll<HTMLElement>("[data-card]")) {
      const name = card.dataset.card ?? "";
      card.classList.toggle("selected", name === preset);
      // Only the chosen card follows the table size; the others keep their own numbers.
      const own = data.presets[name === data.custom ? base() : name]?.players ?? count;
      const values = presetValues(data, name, name === preset ? count : own, read, base());
      if (values) fill(card, values);
    }
    const values = presetValues(data, preset, count, read, base());
    if (values && stats) fill(stats, values);
    // Party games are for people only: no "play now against bots".
    for (const el of form.querySelectorAll<HTMLElement>(".play-bots, .create-actions .or, .play-bots-help")) {
      el.style.display = values?.party ? "none" : "";
    }
    syncProxies(proxies, values ?? {}, yes, no);
    if (baseLabel) baseLabel.textContent = data.presets[base()]?.label ?? base();
    if (mapField) {
      const own = data.presets[preset === data.custom ? base() : preset]?.map;
      const keep = mapField.options[0];
      if (keep && keep.value === "" && own) keep.text = keepText([...mapField.options].map((o) => ({ value: o.value, text: o.text })), own);
    }
    fillEditor(form, editor?.placeholders[base()]);
    const baseValues = data.presets[base()]?.values[String(count)];
    if (baseValues) {
      for (const [name, value] of Object.entries(baseValues)) {
        const el = form.elements.namedItem(name);
        if (el instanceof HTMLInputElement && el.type !== "checkbox") el.placeholder = String(value);
      }
    }
  };

  // Yes/no rules follow the base type until the host opens Custom and changes them.
  const setBaseChecks = (values: Values | undefined) => {
    for (const [name, value] of Object.entries(values ?? {})) {
      const el = form.elements.namedItem(name);
      if (el instanceof HTMLInputElement && el.type === "checkbox" && typeof value === "boolean") el.checked = value;
    }
  };

  // "Start from" chips in Custom: every game type a custom game can start from.
  const buttons = [...form.querySelectorAll<HTMLButtonElement>("[data-base-choice]")];

  const setBase = (name: string, followSize: boolean) => {
    if (baseField instanceof HTMLInputElement) baseField.value = name;
    setBaseChecks(data.presets[name]?.values[players.value]);
    const seats = data.presets[name]?.players;
    if (followSize && seats && [...players.options].some((o) => o.value === String(seats))) {
      players.value = String(seats);
    }
    for (const b of buttons) {
      const on = b.dataset.baseChoice === name;
      b.classList.toggle("selected", on);
      b.setAttribute("aria-pressed", String(on));
    }
  };

  for (const button of buttons) {
    button.addEventListener("click", () => {
      setBase(button.dataset.baseChoice ?? "classic", true);
      render();
    });
  }

  // In Custom, "This game" edits its values in place: each row gets controls that stand
  // for the quick rule or setting below (they are not posted themselves).
  const proxies = stats ? buildProxies(form, stats, data.fields ?? {}) : [];
  const statsBox = form.querySelector<HTMLDetailsElement>("#stats-box");
  if (statsBox && chosen() === data.custom) statsBox.open = true;

  form.addEventListener("change", (event) => {
    const target = event.target as HTMLInputElement;
    if (target.name === "preset") {
      if (target.value !== data.custom) setBase(target.value, true);
      else if (statsBox) statsBox.open = true;
    }
    render();
  });
  form.addEventListener("input", render);
  form.addEventListener("keydown", (event) => onEnter(form, event));
  render();
}

/** An in-place control of "This game" and the form field it stands for. */
interface Proxy { control: HTMLInputElement | HTMLSelectElement; real: HTMLInputElement | HTMLSelectElement; knob: string }

function buildProxies(form: HTMLFormElement, stats: HTMLElement, fields: Record<string, string>): Proxy[] {
  const out: Proxy[] = [];
  for (const dd of stats.querySelectorAll<HTMLElement>("dd[data-stat]")) {
    const knobs = (dd.dataset.stat ?? "").split(" ");
    const reals = knobs.map((k) => {
      const el = fields[k] ? form.elements.namedItem(fields[k]) : null;
      return el instanceof HTMLInputElement || el instanceof HTMLSelectElement ? el : null;
    });
    if (reals.some((r) => r === null)) continue;
    const edit = document.createElement("span");
    edit.className = "stat-edit";
    const label = dd.previousElementSibling?.textContent?.trim() ?? "";
    reals.forEach((real, i) => {
      if (!real) return;
      if (i > 0) edit.append(" / ");
      const control = proxyFor(real);
      control.setAttribute("aria-label", knobs.length > 1 ? `${label} (${i + 1})` : label);
      // The proxy's own events stop here: the form hears the change from the real field,
      // once it holds the new value.
      const copy = (event: Event) => {
        event.stopPropagation();
        if (control instanceof HTMLInputElement && control.type === "checkbox" && real instanceof HTMLInputElement) {
          real.checked = control.checked;
        } else {
          real.value = control.value;
        }
        real.dispatchEvent(new Event("change", { bubbles: true }));
      };
      control.addEventListener("input", copy);
      control.addEventListener("change", copy);
      edit.append(control);
      out.push({ control, real, knob: knobs[i] ?? "" });
    });
    dd.append(edit);
    dd.classList.add("editable");
  }
  return out;
}

function proxyFor(real: HTMLInputElement | HTMLSelectElement): HTMLInputElement | HTMLSelectElement {
  if (real instanceof HTMLSelectElement) return document.createElement("select");
  const input = document.createElement("input");
  input.type = real.type === "checkbox" ? "checkbox" : "text";
  if (input.type === "text") {
    input.inputMode = "numeric";
    input.size = 4;
  }
  return input;
}

/** Proxies show what the game will have: a blank box or a "keep" option shows the
 * summary's value (a chosen map's islets and sea routes included). */
function syncProxies(proxies: Proxy[], values: Values, yes: string, no: string): void {
  for (const { control, real, knob } of proxies) {
    const shown = values[knob];
    if (control instanceof HTMLSelectElement && real instanceof HTMLSelectElement) {
      const texts = [...real.options].map((o) => `${o.value}\u0000${o.text}`).join("\n");
      if (control.dataset.options !== texts) {
        control.replaceChildren(...[...real.options].map((o) => new Option(o.text, o.value)));
        control.dataset.options = texts;
      }
      const keep = control.options[0];
      if (keep && keep.value === "" && typeof shown === "boolean" && [...real.options].some((o) => o.value === "1")) {
        keep.text = `(${shown ? yes : no})`;
      }
      control.value = real.value;
    } else if (control instanceof HTMLInputElement && real instanceof HTMLInputElement) {
      if (control.type === "checkbox") control.checked = real.checked;
      else {
        control.placeholder = shown === undefined || typeof shown === "boolean" ? real.placeholder : String(shown);
        if (document.activeElement !== control) control.value = real.value;
      }
    }
  }
}

/** Enter in the "save as" box saves the settings instead of creating the game. */
export function savesOnEnter(key: string, inputName: string | undefined): boolean {
  return key === "Enter" && inputName === "save_name";
}

function onEnter(form: HTMLFormElement, event: KeyboardEvent): void {
  const target = event.target as HTMLInputElement | null;
  const save = form.querySelector<HTMLButtonElement>('button[name="save_as"]');
  if (!save || !savesOnEnter(event.key, target?.name)) return;
  event.preventDefault();
  form.requestSubmit(save);
}
