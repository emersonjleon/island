// The Party game type (under Custom): two people (a desktop and a phone) race for the cards a roll puts on
// the hexes. The create form hides "play now against bots" for it; a click on a pile on the
// desktop and a tap on the phone each take cards. Run through e2e/run.py.
// Usage: node e2e/party.cjs BASE_URL OUT_DIR
const { chromium, devices } = require("playwright");

const BASE = process.argv[2] || "http://127.0.0.1:8765";
const OUT = process.argv[3] || ".";
const PASSWORD = "Zx9-long-pass!";
const STEP_TIMEOUT_MS = 60_000;
const PHONE = devices["Pixel 7"];

const log = (...a) => console.log(new Date().toISOString().slice(11, 19), "[party]", ...a);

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

async function waitFor(fn, what, timeout = STEP_TIMEOUT_MS) {
  const t0 = Date.now();
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() - t0 > timeout) throw new Error(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 200));
  }
}

function me(page) {
  return page.evaluate(() => {
    const st = window.island?.store;
    const s = st?.state;
    if (!s || st.seat === null) return null;
    const p = s.players.find((x) => x.seat === st.seat);
    return {
      setupDone: p.setup.done, remaining: p.setup.remaining, hand: p.hand ?? {},
      buildable: s.buildable ?? { roads: [], settlements: [] },
      busy: s.constructions.some((c) => c.seat === st.seat),
      walking: s.settlers.some((x) => x.seat === st.seat && (x.step || x.path.length)),
    };
  });
}

async function playSetup(page, who) {
  await waitFor(async () => (await me(page)) !== null, `${who}'s game state`);
  const t0 = Date.now();
  for (;;) {
    const m = await me(page);
    if (m.setupDone) return;
    if (Date.now() - t0 > STEP_TIMEOUT_MS * 2) throw new Error(`${who} could not finish setup`);
    if (!m.busy) {
      const want = (m.remaining.settlement ?? 0) > 0 && m.buildable.settlements.length ? "KeyE"
        : (m.remaining.road ?? 0) > 0 && m.buildable.roads.length ? "KeyR" : null;
      if (want) {
        await page.keyboard.press(want);
        await page.waitForTimeout(150);
        const mode = await page.evaluate(() => window.island.input.mode);
        if (mode && mode.focus !== null) await page.keyboard.press("Enter");
        else await page.keyboard.press("Escape");
        await page.waitForTimeout(600);
      }
    }
    await page.waitForTimeout(300);
  }
}

/** The page position of a pile of cards on the board (null when there is none). */
function pileSpot(page) {
  return page.evaluate(() => {
    const { store, renderer } = window.island;
    const now = window.island.connection.clock?.now?.() ?? 0;
    const piles = Object.entries(store.state?.party?.piles ?? {})
      .filter(([, p]) => !now || p.expires_at - now > 2500);
    if (!piles.length) return null;
    const canvas = document.querySelector("#game canvas, canvas");
    const box = canvas.getBoundingClientRect();
    for (const [id] of piles) {
      const drawn = renderer.piles.get(id);
      if (!drawn) continue;
      const at = renderer.world.toGlobal({ x: drawn.x, y: drawn.y });
      const x = box.left + at.x;
      const y = box.top + at.y;
      // Only a pile the HUD does not cover (the click must reach the board).
      if (document.elementFromPoint(x, y) !== canvas) continue;
      const pile = store.state.party.piles[id];
      return { id: Number(id), x, y, resource: pile.resource, cards: pile.cards };
    }
    return null;
  });
}

function cardsOf(m) { return Object.values(m.hand).reduce((a, b) => a + b, 0); }

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? { executablePath: process.env.E2E_CHROMIUM } : {});
  const desk = await (await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 })).newPage();
  const phone = await (await browser.newContext({ ...PHONE })).newPage();
  for (const [p, n] of [[desk, "desk"], [phone, "phone"]]) {
    p.on("pageerror", (e) => { console.error(`${n} page error:`, e.message); process.exitCode = 1; });
    p.on("websocket", (ws) => ws.on("framesent", (f) => {
      if (process.env.E2E_TRACE && String(f.payload).includes("claim")) log(n, ">>", String(f.payload).slice(0, 200));
    }).on("framereceived", (f) => {
      const text = String(f.payload);
      if (text.includes('"t":"reject"')) log(n, "server refused:", text.slice(0, 200));
    }));
  }
  try {
    log("sign up; the desktop picks Party: no 'play now against bots'");
    await signUp(desk, "fiestera");
    await signUp(phone, "rapido");
    await desk.goto(`${BASE}/lobby/#create-game`);
    await desk.click('.preset-card[data-card="custom"]');
    await desk.click('[data-base-choice="party"]');
    await desk.selectOption("#id_max_players", "2");
    await desk.waitForTimeout(300);
    if (await desk.isVisible('button[name="play_bots"]')) throw new Error("Party still offers to play against bots");
    if (await desk.isVisible(".chat-panel .chat-close")) await desk.click(".chat-panel .chat-close");
    await desk.locator(".create-game").screenshot({ path: `${OUT}/party-create.png` });
    await Promise.all([desk.waitForURL(/\/lobby\/[A-Z0-9]+\//), desk.click("main form.stacked button[type=submit]")]);
    const code = desk.url().match(/\/lobby\/([A-Z0-9]+)\//)[1];
    if (await desk.locator('form[action$="/bots/"], .add-bot').count()) throw new Error("the waiting room offers bots");

    log("the phone joins; the game starts");
    await phone.goto(`${BASE}/lobby/${code}/`);
    await Promise.all([phone.waitForNavigation(), phone.click(`form[action$="/join/"] button`)]);
    await Promise.all([phone.waitForNavigation(), phone.click(`form[action$="/ready/"] button`)]);
    await desk.reload();
    await Promise.all([
      desk.waitForURL(`**/play/${code}/`, { timeout: STEP_TIMEOUT_MS }),
      phone.waitForURL(`**/play/${code}/`, { timeout: STEP_TIMEOUT_MS }),
      desk.click(`form[action$="/start/"] button`),
    ]);
    await Promise.all([playSetup(desk, "desk"), playSetup(phone, "phone")]);

    log("a roll puts cards on the hexes; the desktop clicks them");
    let spot = await waitFor(() => pileSpot(desk), "cards on a hex");
    await desk.waitForTimeout(250);
    await desk.screenshot({ path: `${OUT}/party-desk-cards.png` });
    await phone.screenshot({ path: `${OUT}/party-phone-cards.png` });
    spot = await waitFor(() => pileSpot(desk), "fresh cards on a hex");
    const before = cardsOf(await me(desk));
    log("clicking pile", JSON.stringify(spot));
    await desk.mouse.click(spot.x, spot.y);
    await waitFor(async () => cardsOf(await me(desk)) > before, "the desktop taking the cards", 5_000);
    log("desktop took", spot.cards, spot.resource);
    await desk.waitForTimeout(120);
    await desk.screenshot({ path: `${OUT}/party-desk-taken.png` });

    log("on the next roll the phone taps them");
    const was = cardsOf(await me(phone));
    spot = await waitFor(async () => {
      const s = await pileSpot(phone);
      return s && s.id !== spot.id ? s : null;
    }, "new cards on a hex");
    await phone.touchscreen.tap(spot.x, spot.y);
    await waitFor(async () => cardsOf(await me(phone)) > was, "the phone taking the cards", 5_000);
    await phone.waitForTimeout(120);
    await phone.screenshot({ path: `${OUT}/party-phone-taken.png` });
    log("piles sharing a hex spread out, and a pile of several cards shows a stack (drawn on the desktop only)");
    await desk.evaluate(() => {
      const { store } = window.island;
      const hex = store.board.hexes.find((h) => h.land && h.terrain && h.terrain !== "desert").id;
      const far = window.island.connection.clock.now() + 60_000;
      store.state.party = { piles: {
        "901": { hex, resource: "grain", cards: 3, stake: {}, expires_at: far },
        "902": { hex, resource: "grain", cards: 1, stake: { [String(store.seat)]: 1 }, expires_at: far },
      } };
      store.version += 1;
    });
    await desk.waitForTimeout(500);
    await desk.screenshot({ path: `${OUT}/party-desk-stack.png` });
    log("PASS");
  } catch (err) {
    console.error("FAIL:", err.message);
    await desk.screenshot({ path: `${OUT}/party-failure-desk.png` }).catch(() => {});
    await phone.screenshot({ path: `${OUT}/party-failure-phone.png` }).catch(() => {});
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
})();
