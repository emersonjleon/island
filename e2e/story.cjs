// Story mode: a new player opens the story, only the first mission is open; it starts
// paused behind its opening scene, the objectives follow what the player does, and giving
// up ends in the "not accomplished" dialog. Run through e2e/run.py.
// Usage: node e2e/story.cjs BASE_URL OUT_DIR
// STORY_WIN=1 also plays the first mission to the end (several minutes, at the game's pace).
const { chromium } = require("playwright");

const BASE = process.argv[2] || "http://127.0.0.1:8765";
const OUT = process.argv[3] || ".";
const PASSWORD = "Zx9-long-pass!";
const WIN = !!process.env.STORY_WIN;
const LANG = process.env.STORY_LANG || "en";

const log = (...a) => console.log(new Date().toISOString().slice(11, 19), "[story]", ...a);

async function signUp(page, name) {
  await page.goto(`${BASE}/accounts/signup/`);
  const names = await page.$$eval("main form input", (is) => is.map((i) => i.name));
  for (const n of names) {
    if (n === "csrfmiddlewaretoken" || n.startsWith("initial-")) continue;
    const value = /pass/.test(n) ? PASSWORD : /mail/.test(n) ? `${name}@example.com` : name;
    await page.fill(`main form input[name="${n}"]`, value);
  }
  await Promise.all([page.waitForNavigation(), page.click("main form button[type=submit]")]);
  if (page.url().includes("/signup/")) throw new Error(`sign-up failed for ${name}: ${await page.textContent("main")}`);
}

const shot = (page, name) => page.screenshot({ path: `${OUT}/e2e-story-${name}.png` });
const active = (page) => page.evaluate(() => window.island.store.state.mission.objectives.find((o) => o.active)?.id ?? null);
const until = (page, id, timeout) => page.waitForFunction(
  (want) => window.island.store.state.mission.objectives.find((o) => o.active)?.id === want, id, { timeout });

/** Sends an intent as the interface would; the game may refuse it (the next try will do). */
const send = (page, intent) => page.evaluate((i) => { window.island.connection.send(i); }, intent);

async function enter(page, button) {
  await Promise.all([page.waitForURL(/\/play\/[A-Z0-9]+\/$/, { timeout: 60_000 }), page.click(button)]);
  await page.waitForFunction(() => window.island?.store?.state && window.island?.store?.board);
}

async function readScene(page) {
  while (await page.locator(".story-next").count()) await page.click(".story-next");
  await page.waitForTimeout(500);
}

async function finishFirstMission(page) {
  log("play on until the mission is won");
  await page.waitForFunction(() => {
    const { store, connection } = window.island;
    const s = store.state;
    if (s.phase === "finished") return true;
    const me = s.players[store.seat];
    const hand = me.hand ?? {};
    const settler = s.settlers[0];
    if (s.constructions.length || settler.step || settler.path?.length) return false;
    const roads = s.buildable?.roads ?? [];
    if (roads.length) {
      const ends = (e) => store.board.edges.find((x) => x.id === e).v;
      const here = roads.find((e) => ends(e).includes(settler.vertex));
      if (here !== undefined) connection.send({ a: "build", kind: "road", edge: here });
      else connection.send({ a: "move_settler", settler: settler.id, to_vertex: ends(roads[0])[0], mode: "replace" });
    } else {
      const want = hand.lumber ? "brick" : "lumber";
      const give = Object.keys(hand).find((r) => hand[r] >= 4 + (r === "lumber" || r === "brick" ? 1 : 0));
      if (give) connection.send({ a: "bank_trade", give: { [give]: 4 }, get: { [want]: 1 } });
    }
    return false;
  }, undefined, { polling: 1500, timeout: 900_000 });
}

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? { executablePath: process.env.E2E_CHROMIUM } : {});
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 })).newPage();
  page.on("pageerror", (e) => { console.error("page error:", e.message); process.exitCode = 1; });
  try {
    log("sign up and open the story: only the first mission is open");
    await signUp(page, `castaway${LANG}`);
    if (LANG !== "en") await Promise.all([page.waitForNavigation(), page.selectOption("#language-select", { value: LANG })]);
    await page.click('.site-nav a[href="/story/"]');
    await shot(page, "map");
    const rows = await page.$$eval(".story-missions li", (ls) => ls.map((l) => l.className));
    if (rows.length !== 7 || rows[0] !== "open" || rows.slice(1).some((c) => c !== "locked")) throw new Error(`missions: ${rows}`);

    log("the first mission starts paused, behind its opening scene");
    await enter(page, '[data-mission="c1m1"] button');
    await page.waitForSelector(".story-scene");
    if (!(await page.evaluate(() => window.island.store.state.pause.paused))) throw new Error("the mission is not paused");
    await readScene(page);
    await shot(page, "scene");
    await page.click(".story-start");
    await page.waitForFunction(() => !window.island.store.state.pause.paused);
    await page.waitForSelector(".hud-mission li.active");
    await page.waitForTimeout(800);
    await shot(page, "objectives");

    log("walk to the cove, settle and build a road");
    const { settler, vertex } = await page.evaluate(() => {
      const s = window.island.store.state;
      return { settler: s.settlers[0].id, vertex: s.mission.objectives[0].at[0] };
    });
    await send(page, { a: "move_settler", settler, to_vertex: vertex, mode: "replace" });
    await until(page, "settle", 60_000);
    await send(page, { a: "build", kind: "settlement", vertex });
    await until(page, "road", 60_000);
    await page.setViewportSize({ width: 412, height: 860 });
    await page.waitForTimeout(900);
    await shot(page, "phone");
    await page.setViewportSize({ width: 1280, height: 800 });
    const edge = await page.evaluate(() => window.island.store.state.buildable.roads[0]);
    await send(page, { a: "build", kind: "road", edge });
    await until(page, "collect", 60_000);
    log("now:", await active(page));

    if (WIN) {
      await finishFirstMission(page);
      await page.waitForSelector(".story-over.won");
      await page.waitForTimeout(500);
      await shot(page, "won");
      log("the next mission opens from the dialog");
      await enter(page, ".story-over .primary");
      await page.waitForSelector(".story-scene");
      await page.goto(`${BASE}/story/`);
      await shot(page, "map-won");
      return;
    }
    log("giving up loses the mission; it can be tried again");
    await send(page, { a: "resign" });
    await page.waitForSelector(".story-over.lost");
    await page.waitForTimeout(400);
    await shot(page, "lost");
    await enter(page, ".story-over .primary");
    await page.waitForSelector(".story-scene");
    log("done");
  } catch (e) {
    await shot(page, "error").catch(() => {});
    console.error(e);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
