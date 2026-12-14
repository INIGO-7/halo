// With Playwright and Chromium installed, run node competition/space/tests/demo.cjs <build directory>.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { chromium } = require("playwright");

const root = process.argv[2];
const { examples } = JSON.parse(readFileSync(join(root, "examples.json"), "utf8"));
const origin = "https://space.test";

async function exercise(browser, mobile) {
  const page = await browser.newPage({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    isMobile: mobile, hasTouch: mobile, reducedMotion: mobile ? "reduce" : "no-preference",
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  const uploads = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === origin) return route.fulfill({ path: join(root, url.pathname) });
    const headers = { "Access-Control-Allow-Origin": origin };
    if (url.pathname === "/result/fc-example") {
      return route.fulfill({ json: { text: JSON.stringify(examples[0].ours) }, headers });
    }
    if (url.pathname === "/extract" && request.method() === "POST") {
      uploads.push(request.postDataJSON().media_type);
      if (uploads.length === 2) return route.fulfill({ json: { call_id: "fc-example" }, headers });
      return route.fulfill({ status: 429, json: { detail: "Test quota exhausted" }, headers });
    }
    return route.abort();
  });
  if (!mobile) await page.clock.install();
  await page.goto(origin + "/index.html");
  const state = async name => {
    await page.locator(`#stage[data-state="${name}"]`).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      `Page overflows horizontally in ${name}`);
  };
  const processInvoice = async (previousUploads = 0) => {
    await state("ready");
    assert.equal(uploads.length, previousUploads, "Selecting a file must not send it to the model");
    await page.click("#process");
    await state("result");
  };
  const rewind = async () => {
    await page.click("#rewind");
    await state("pick");
    await page.locator("#deck button.card").first().waitFor();
  };

  await state("pick");
  const steps = page.locator(".steps button");
  const choose = steps.nth(0), processStep = steps.nth(1), inspect = steps.nth(2);
  assert.ok(await inspect.isDisabled(), "Inspect requires a selected invoice");
  const cards = page.locator("#deck button.card");
  assert.equal(await cards.count(), examples.length);
  if (!mobile) {
    await page.hover("#deck");
    await page.mouse.wheel(0, 100);
    await page.locator('.card[aria-current="true"]').nth(0).waitFor();
    await page.waitForFunction(() => document.querySelectorAll(".card")[1].tabIndex === 0);
    await page.click("#prev");
  }
  const seen = new Set();
  const indices = mobile ? examples.map((_, i) => i) : [0, 1];
  for (const index of indices) {
    const card = cards.nth(index);
    const src = await card.locator("img").getAttribute("src");
    const sample = examples.find(example => src.includes(example.id));
    assert.ok(sample && !seen.has(sample.id), "Each pick should identify a distinct invoice");
    seen.add(sample.id);
    if (index > 0) {
      await page.click("#next");
      assert.equal(await card.getAttribute("aria-current"), "true");
    }
    if (mobile && index === 1) {
      await processStep.tap();
      await state("ready");
      await inspect.tap();
      await state("result");
    } else {
      if (mobile) await card.tap();
      else if (index === 0) await card.press("Enter");
      else await card.click();
      await processInvoice();
    }
    const original = page.locator("#original");
    await original.waitFor();
    assert.ok((await original.getAttribute("src")).includes(sample.id));
    await original.evaluate(image => image.decode());
    if (!mobile) {
      await original.hover();
      await page.waitForFunction(() => getComputedStyle(document.querySelector("#lens")).opacity === "1");
      assert.match(await page.locator("#lens").evaluate(el => el.style.backgroundImage), new RegExp(sample.id));
    }
    const verdict = await page.locator(".res-head .badge").textContent();
    assert.equal(verdict, sample.outcome.ours_doc_exact ? "doc_exact ✓" : "doc_exact ✗");
    const compare = page.locator("#cmp-switch");
    assert.equal(await compare.getAttribute("aria-checked"), "false");
    await compare.click();
    assert.equal(await compare.getAttribute("aria-checked"), "true");
    await page.click('#screen-result [data-view="json"]');
    const output = page.locator('#screen-result [data-pane="json"] pre').last();
    await output.waitFor();
    assert.deepEqual(JSON.parse(await output.textContent()), sample.ours);
    await rewind();
  }

  await page.click("#own-open");
  await page.setInputFiles("#own-file", join(root, examples[0].image));
  await processInvoice();
  assert.deepEqual(uploads, ["image/jpeg"]);
  assert.match(await page.innerText("#screen-result"), /Test quota exhausted/);
  await rewind();
  if (mobile) {
    await page.click("#own-open");
    await page.setInputFiles("#own-file", join(root, examples[0].image));
    await processInvoice(1);
    assert.deepEqual(uploads, ["image/jpeg", "image/jpeg"]);
    assert.equal(await page.locator("#cmp-switch").count(), 0);
    await processStep.tap();
    await state("ready");
    await inspect.tap();
    await state("result");
    assert.equal(uploads.length, 2, "Revisiting a live result must reuse the response");
    await page.click('[data-view="json"]');
    assert.deepEqual(JSON.parse(await page.innerText(".json-view pre")), examples[0].ours);
    await choose.tap();
    await state("pick");
    assert.ok(await inspect.isDisabled(), "Rewinding must clear the selected invoice");
  }
  if (!mobile) {
    await page.locator("#pipeline").evaluate(el => el.scrollIntoView({ behavior: "instant" }));
    await page.locator("#pipe.playing").waitFor();
    await page.clock.fastForward(18100);
    const active = page.locator('#pipe [aria-selected="true"]');
    assert.equal(await active.getAttribute("id"), "step-real");
    await page.click("#rotation");
    await page.clock.fastForward(18100);
    assert.equal(await active.getAttribute("id"), "step-real");
  } else {
    assert.equal(await page.innerText("#rotation"), "Play");
  }
  await page.click("#step-sft");
  await page.locator("#pipe-detail .spark").waitFor();
  await page.click("#tab-official");
  await page.locator("#res-official .seeds").waitFor();
  await page.click('#chips [data-channel="scan"]');
  assert.equal(await page.locator(".tile:visible").count(),
    examples.filter(e => e.metadata.channel === "scan").length);
  await page.locator(".tile:visible").first().click();
  await page.locator("#lightbox pre").waitFor();
  await page.keyboard.press("Escape");
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH });
  try {
    await exercise(browser, false);
    await exercise(browser, true);
  } finally {
    await browser.close();
  }
})();
