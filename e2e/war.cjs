// War on a phone, with taps only: a person starts a Combat game against bots, trains a
// soldier from the menu of the city and from the War panel, sends the soldiers to plunder
// a rival's building picked on the map, and answers an attack alert. e2e/fast_game.json
// lets everybody attack from the first age. Run through e2e/run.py.
// Usage: node e2e/war.cjs BASE_URL OUT_DIR
const { chromium, devices } = require("playwright");

const BASE = process.argv[2] || "http://127.0.0.1:8765";
const OUT = process.argv[3] || ".";
const PASSWORD = "Zx9-long-pass!";
const STEP_TIMEOUT_MS = 60_000;

const log = (...a) => console.log(new Date().toISOString().slice(11, 19), "[war]", ...a);

async function signUp(page, name) {
  await page.goto(`${BASE}/accounts/signup/`);
  const names = await page.$$eval("main form input", (is) => is.map((i) => i.name));
  for (const n of names) {
    if (n === "csrfmiddlewaretoken" || n.startsWith("initial-")) continue;
    const value = /pass/.test(n) ? PASSWORD : /mail/.test(n) ? `${name}@example.com` : name;
    await page.fill(`main form input[name="${n}"]`, value);
  }
  await Promise.all([page.waitForNavigation(), page.click("main form button[type=submit]")]);
  if (page.url().includes("/signup/")) throw new Error(`sign-up failed for ${name}`);
}

const view = (page) => page.evaluate(() => {
  const { state: s, seat } = window.island.store;
  const p = s.players.find((x) => x.seat === seat);
  return {
    seat, done: p.setup.done, remaining: p.setup.remaining, buildable: s.buildable,
    busy: s.constructions.some((c) => c.seat === seat), buildings: s.buildings,
    mine: s.settlers.filter((x) => x.seat === seat), targets: s.conflict?.targets ?? {},
  };
});

async function until(page, fn, what) {
  const t0 = Date.now();
  for (;;) {
    const v = await view(page);
    if (fn(v)) return v;
    if (Date.now() - t0 > STEP_TIMEOUT_MS) throw new Error(`timed out waiting for ${what}`);
    await page.waitForTimeout(200);
  }
}

const build = (page, kind, target) => page.evaluate(([k, t]) => window.island.input.build(k, t), [kind, target]);

/** Bring a corner to the middle of the screen and tap it. */
async function tapVertex(page, v) {
  const at = await page.evaluate((v) => {
    const { input, renderer } = window.island;
    const p = input.geometry().vertex[v];
    renderer.centerOn(p);
    const s = renderer.worldToScreen(p);
    const box = document.querySelector(".game-canvas").getBoundingClientRect();
    return { x: box.left + s.x, y: box.top + s.y };
  }, v);
  await page.touchscreen.tap(at.x, at.y);
}

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? { executablePath: process.env.E2E_CHROMIUM } : {});
  const page = await (await browser.newContext({ ...devices["Pixel 7"] })).newPage();
  page.on("pageerror", (e) => { console.error("page error:", e.message); process.exitCode = 1; });
  try {
    log("sign up and play Combat against bots");
    await signUp(page, "warlord");
    await page.goto(`${BASE}/lobby/#create-game`);
    await page.click('.preset-card[data-card="custom"]');
    await page.evaluate(() => document.querySelector('[data-base-choice="combat"]').click());
    await Promise.all([page.waitForURL(/\/play\/[A-Z0-9]+\/$/, { timeout: STEP_TIMEOUT_MS }), page.click('button[name="play_bots"]')]);
    await page.waitForFunction(() => window.island?.store?.state && window.island?.store?.board);

    log("setup, then a city");
    for (;;) {
      const v = await view(page);
      if (v.done) break;
      if (!v.busy) {
        if ((v.remaining.settlement ?? 0) > 0 && v.buildable.settlements.length) await build(page, "settlement", v.buildable.settlements[0]);
        else if (v.buildable.roads.length) await build(page, "road", v.buildable.roads[0]);
      }
      await page.waitForTimeout(300);
    }
    let v = await until(page, (x) => x.buildable.cities.length, "a place for a city");
    await build(page, "city", v.buildable.cities[0]);
    v = await until(page, (x) => x.buildings.some((b) => b.seat === x.seat && b.kind === "city"
      && x.mine.some((s) => s.vertex === b.vertex && !s.step)), "a city with the settler in it");
    const city = v.buildings.find((b) => b.seat === v.seat && b.kind === "city").vertex;

    log("tapping the settler in the city offers to train it");
    await tapVertex(page, city);
    await page.waitForSelector(".game-menu button small");
    await page.screenshot({ path: `${OUT}/e2e-war-menu.png` });
    await page.tap('.game-menu button:has(small):not([aria-disabled="true"])');
    v = await until(page, (x) => x.mine.some((s) => s.soldier), "the soldier");

    log("the War panel sends it: pick a rival's building in red");
    await page.waitForFunction(() => {
      const { store, input } = window.island;
      return input.candidates("attack").some((c) => c >= 0) && store.state.phase === "running";
    }, null, { timeout: STEP_TIMEOUT_MS });
    await page.tap(".war-open");
    await page.screenshot({ path: `${OUT}/e2e-war-panel.png` });
    await page.tap(".war-attack");
    const target = await page.evaluate(() => window.island.input.candidates("attack").find((c) => c >= 0));
    await tapVertex(page, target);
    await page.tap(".game-menu button");
    await until(page, (x) => Object.values(x.targets).some((t) => t.kind === "plunder" && t.target === target), "the order to plunder");

    log("an attack alert: Defend sends the soldier home");
    await page.evaluate((city) => {
      const { store, connection } = window.island;
      const by = store.state.players.find((p) => p.seat !== store.seat).seat;
      store.state.conflict.warnings = [{ by, seat: store.seat, kind: "siege", target: city, arrive: connection.clock.now() + 30_000 }];
    }, city);
    await page.waitForSelector(".hud-attack");
    await page.screenshot({ path: `${OUT}/e2e-war-alert.png` });
    await page.tap(".attack-defend");
    await until(page, (x) => !Object.keys(x.targets).length, "the soldier to turn back");
    log("PASS");
  } catch (err) {
    console.error("FAIL [war]:", err.message);
    await page.screenshot({ path: `${OUT}/e2e-war-failure.png` }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
