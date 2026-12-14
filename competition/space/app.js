// SpeedyOCR landing: the pick → grab → scan → result demo, the live mode, and the sections below it. No dependencies.

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const RESULTS = JSON.parse($("#results-data").textContent);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const stemOf = (path) => path.split("/").pop().replace(/\.[a-z]+$/, "");

const PICKS = [
  ["000074", "Invoice with IRPF", "Tax withholding"],
  ["000027", "Credit note", "Corrected charges"],
  ["000041", "Construction invoice", "VAT by item"],
  ["000196", "49-line invoice", "Renovation work"],
  ["000180", "Coach ticket", "Zaragoza to Barcelona"],
  ["000213", "Supermarket receipt", "Phone capture"],
  ["000289", "Services invoice", "Professional fees"],
  ["000085", "Grocery receipt", "Fresh food"],
  ["000036", "Reverse-charge invoice", "Installation work"],
  ["000271", "Household supplies", "Detailed receipt"],
  ["000004", "Mixed VAT receipt", "Multiple tax rates"],
  ["000070", "Transport ticket", "Bilbao to Santander"],
];
const CHANNEL = { digital: "Digital", scan: "Scan", photo: "Photo" };
const DOC_TYPE = { factura: "Invoice", factura_simplificada: "Simplified invoice (receipt)", rectificativa: "Credit note", no_factura: "Not an invoice" };
// doc_exact's critical fields; a no_factura counts on its type alone.
const CRITICAL = ["supplier.tax_id", "invoice_number", "issue_date", "currency", "total", "tax_breakdown"];

// ---------------------------------------------------------------- JSON helpers

// The scorer's extraction rule: drop closed <think> blocks, then try the whole text, each code block, and the
// span from the first "{" to the last "}". Nothing is repaired.
function extractJson(raw) {
  const text = (raw || "").replace(/<think>[\s\S]*?<\/think>/g, "").trim();
  const candidates = [text, ...[...text.matchAll(/```(?:json)?\s*([\s\S]*?)```/g)].map((m) => m[1])];
  const first = text.indexOf("{"), last = text.lastIndexOf("}");
  if (first >= 0 && last > first) candidates.push(text.slice(first, last + 1));
  for (const c of candidates) {
    try {
      const value = JSON.parse(c);
      if (value && typeof value === "object" && !Array.isArray(value)) return value;
    } catch (e) { /* next candidate */ }
  }
  return null;
}
const rawOf = (p) => ("unparsed_output" in p ? p.unparsed_output : JSON.stringify(p, null, 2));
const parsedOf = (p) => ("unparsed_output" in p ? extractJson(p.unparsed_output) : p);
const get = (obj, path) => path.split(".").reduce((o, k) => (o && typeof o === "object" ? o[k] : undefined), obj);

function highlight(json) {
  const token = /("(?:\\.|[^"\\])*")(\s*:)?|(-?\b\d+(?:\.\d+)?\b)|\b(true|false|null)\b/g;
  let out = "", last = 0;
  for (const m of json.matchAll(token)) {
    out += esc(json.slice(last, m.index));
    const [, str, colon, num, lit] = m;
    if (str) out += colon ? `<span class="j-k">${esc(str)}</span>${colon}` : `<span class="j-s">${esc(str)}</span>`;
    else if (num) out += `<span class="j-n">${num}</span>`;
    else out += `<span class="j-l">${lit}</span>`;
    last = m.index + m[0].length;
  }
  return out + esc(json.slice(last));
}

// ---------------------------------------------------------------- field table

const show = (v) => (v === undefined ? "missing" : v === null ? "null" : typeof v === "object" ? JSON.stringify(v) : String(v));
const FIELDS = [
  { path: "document_type", label: "Document type" },
  { path: "supplier.name", label: "Supplier" },
  { path: "supplier.tax_id", label: "Supplier NIF" },
  { path: "customer.name", label: "Customer" },
  { path: "customer.tax_id", label: "Customer NIF" },
  { path: "invoice_number", label: "Invoice no." },
  { path: "issue_date", label: "Issue date" },
  { path: "currency", label: "Currency" },
  { path: "tax_breakdown", label: "VAT breakdown", kind: "tax" },
  { path: "withholding", label: "Withholding", kind: "wh", verdicts: ["withholding.rate", "withholding.amount"] },
  { path: "total", label: "Total" },
  { path: "regime_notes", label: "Regime note", optional: true },
  { path: "supplied_expenses", label: "Supplied expenses", optional: true },
  { path: "other_charges", label: "Other charges", optional: true },
  { path: "lines", label: "Line items", kind: "lines", unscored: true },
];

// With `gold`, each cell that differs from the label's cell at the same position is marked, with the expected value.
function taxTable(rows, gold) {
  if (!Array.isArray(rows) || !rows.length) return `<span class="v">${esc(show(rows))}</span>`;
  const surcharge = rows.some((r) => r && r.surcharge_rate) || (gold || []).some((r) => r && r.surcharge_rate);
  const keys = ["vat_rate", "base", "vat_amount", ...(surcharge ? ["surcharge_amount"] : [])];
  const cell = (r, k, i) => {
    const text = esc(show(r[k])) + (k === "vat_rate" ? " %" : "");
    if (!gold) return `<td>${text}</td>`;
    const want = gold[i] ? show(gold[i][k]) : "no row";
    return show(r[k]) === want ? `<td>${text}</td>` : `<td class="diff">${text}<small>${esc(want)}</small></td>`;
  };
  const body = rows.map((r, i) => `<tr>${keys.map((k) => cell(r || {}, k, i)).join("")}</tr>`).join("");
  const missing = gold && gold.length > rows.length ? `<div class="more diff-note">${gold.length - rows.length} VAT row(s) missing</div>` : "";
  return `<table class="mini"><thead><tr><th>VAT</th><th>Base</th><th>Quota</th>${surcharge ? "<th>Surch.</th>" : ""}</tr></thead><tbody>${body}</tbody></table>${missing}`;
}
function linesTable(rows) {
  if (!Array.isArray(rows) || !rows.length) return `<span class="v">${esc(show(rows))}</span>`;
  const shown = rows.slice(0, 6).map((r) => `<tr><td>${esc(show(r?.description))}</td><td>${esc(show(r?.quantity))}</td><td>${esc(show(r?.amount))}</td></tr>`).join("");
  const more = rows.length > 6 ? `<div class="more">+ ${rows.length - 6} more lines</div>` : "";
  return `<table class="mini"><thead><tr><th>Description</th><th>Qty</th><th>Amount</th></tr></thead><tbody>${shown}</tbody></table>${more}`;
}
const whText = (w) => (w && typeof w === "object" ? (w.rate === null && w.amount === null ? "none" : `${show(w.rate)} %: ${show(w.amount)}`) : show(w));
const fieldText = (field, value) => (field.kind === "wh" ? whText(value) : field.path === "document_type" && value ? `${value}` : show(value));
const compactTax = (rows) => (Array.isArray(rows) ? rows.map((r) => `${show(r.vat_rate)} %: ${show(r.base)} + ${show(r.vat_amount)}`).join(" · ") || "[]" : show(rows));
const compactValue = (field, value) => (field.kind === "tax" ? compactTax(value) : field.kind === "lines" ? `${(value || []).length} lines` : fieldText(field, value));

// ---------------------------------------------------------------- stage

const stage = $("#stage"), deck = $("#deck"), picker = $("#picker"), hand = $("#hand");
const machine = $("#machine"), processButton = $("#process"), lcd = $("#lcd");
const output = $("#output"), screen = $("#screen"), result = $("#screen-result");
const original = $("#original"), flight = $("#flight"), announcement = $("#stage-status");
const examples = JSON.parse($("#samples").textContent);
const items = PICKS.map(([suffix, title, detail]) => {
  const example = examples.find(e => e.id.endsWith(suffix));
  return { ...example, title, detail, src: "docs/" + stemOf(example.image) + ".webp" };
});
let current = 0, selected;
const steps = $$(".steps button");

function setState(state, message = "") {
  stage.dataset.state = state;
  const step = ["pick", "grab"].includes(state) ? 0 : ["result", "rewind"].includes(state) ? 2 : 1;
  const moving = !["pick", "ready", "result"].includes(state);
  steps.forEach((button, i) => {
    button.disabled = moving || i === step || (i === 2 && (!selected || processButton.disabled));
    if (i === step) button.setAttribute("aria-current", "step");
    else button.removeAttribute("aria-current");
  });
  $("#prompt").hidden = state !== "pick";
  $("#explain").hidden = !message;
  $("#explain").textContent = message;
  announcement.textContent = message;
}

function browse(index, focus = false) {
  const previous = current;
  current = (index + items.length) % items.length;
  const cards = $$(".card", deck);
  cards.forEach((card, i) => {
    const d = i - current;
    // The full page opens between two folded groups of document edges.
    card.style.setProperty("--distance", d);
    card.style.setProperty("--depth", Math.abs(d));
    card.style.setProperty("--side", Math.sign(d));
    card.style.zIndex = cards.length - Math.abs(d);
    card.tabIndex = d ? -1 : 0;
    card.setAttribute("aria-current", String(!d));
  });
  deck.style.setProperty("--center", current - (cards.length - 1) / 2);
  // Crossfade the incoming sheet while its neighbors slide apart.
  if (!REDUCED && previous !== current) {
    cards[previous].getAnimations().filter(a => a.id === "reveal").forEach(a => a.cancel());
    cards[current].animate([{ opacity: .14 }, { opacity: 1 }],
      { id: "reveal", duration: 230, easing: "ease-out" });
  }
  const item = items[current];
  $("#choose strong").textContent = item.title;
  $("#choose small").textContent = CHANNEL[item.metadata.channel] + " · " + item.detail;
  $("#choose").setAttribute("aria-label", "Select " + item.title);
  if (focus) cards[current].focus({ preventScroll: true });
}

function buildDeck() {
  let touchStart, swiped = false;
  let lastWheel = -Infinity, travel = 0, hoverFrame, lastHover = -100;
  items.forEach((item, index) => {
    const card = document.createElement("button");
    card.className = "card";
    card.innerHTML = '<img alt="" src="thumbs/' + stemOf(item.image) + '.webp">';
    card.setAttribute("aria-label", "Choose " + item.title + ", " + item.detail);
    card.addEventListener("pointermove", e => {
      if (e.pointerType !== "mouse" || Math.abs(lastHover - e.clientX) < 3) return;
      lastHover = e.clientX;
      cancelAnimationFrame(hoverFrame);
      if (current !== index) hoverFrame = requestAnimationFrame(() => browse(index));
    });
    card.addEventListener("click", e => {
      cancelAnimationFrame(hoverFrame);
      if (!swiped || !e.detail) {
        if (index !== current) browse(index);
        pick(item, card);
      }
    });
    deck.append(card);
  });
  deck.addEventListener("keydown", e => {
    const delta = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (delta) {
      e.preventDefault();
      browse(current + delta, true);
    }
  });
  deck.addEventListener("wheel", e => {
    if (e.ctrlKey || stage.dataset.state !== "pick") return;
    const axis = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    const delta = axis * (e.deltaMode === 1 ? 24 : e.deltaMode === 2 ? 100 : 1);
    if ((current === 0 && delta < 0) || (current === items.length - 1 && delta > 0)) return;
    e.preventDefault();
    cancelAnimationFrame(hoverFrame);
    if (e.timeStamp - lastWheel > 150 || delta * travel < 0) travel = 0;
    lastWheel = e.timeStamp;
    travel += delta;
    if (Math.abs(travel) >= 75) {
      browse(current + Math.sign(travel));
      travel = 0;
    }
  }, { passive: false });
  deck.addEventListener("pointerdown", e => {
    swiped = false;
    if (e.pointerType === "touch") touchStart = e.clientX;
  });
  deck.addEventListener("pointermove", e => {
    if (touchStart === undefined || e.pointerType !== "touch") return;
    const dx = e.clientX - touchStart;
    if (!REDUCED) deck.style.translate = Math.max(-28, Math.min(28, dx * .45)) + "px";
    if (Math.abs(dx) >= 44) {
      swiped = true;
      browse(current - Math.sign(dx));
      touchStart = e.clientX;
    }
  });
  const release = e => {
    if (touchStart === undefined) return;
    const dx = e.clientX - touchStart;
    if (e.type === "pointerup" && !swiped && Math.abs(dx) > 24) {
      swiped = true;
      browse(current - Math.sign(dx));
    }
    touchStart = undefined;
    deck.style.translate = "";
  };
  deck.addEventListener("pointerup", release);
  deck.addEventListener("pointercancel", release);
  $("#prev").onclick = () => browse(current - 1);
  $("#next").onclick = () => browse(current + 1);
  $("#choose").onclick = () => pick(items[current], $(".card[aria-current=true]", deck));
  browse(0);
}

stage.addEventListener("pointermove", e => {
  if (REDUCED || e.pointerType !== "mouse" || stage.dataset.state !== "ready") return;
  const bounds = stage.getBoundingClientRect();
  $("#arm").style.transform = "translateY(" + ((e.clientY - bounds.top) / bounds.height - .5) * 70 + "px)";
});

function move(el, frames, duration, easing = "cubic-bezier(.27,.75,.22,1)") {
  if (REDUCED) return Promise.resolve();
  const reverse = stage.dataset.state === "rewind";
  return el.animate(frames, {
    duration: reverse ? duration / 10 : duration,
    direction: reverse ? "reverse" : "normal", easing
  }).finished;
}

function center(element) {
  const r = element.getBoundingClientRect();
  return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
}

function placeFlight(point) {
  const scene = $(".scene").getBoundingClientRect();
  flight.style.left = point.x - scene.x + "px";
  flight.style.top = point.y - scene.y + "px";
}

function contactPoint(target) {
  const tip = center($(".reach i"));
  const dx = (target.x - tip.x) * .52;
  const dy = (target.y - tip.y) * .52;
  return { dx, dy, x: tip.x + dx, y: tip.y + dy };
}

async function reachFor(target) {
  const contact = contactPoint(target);
  const { dx, dy, x, y } = contact;
  const reach = "translate(" + dx + "px," + dy + "px)";
  placeFlight(target);
  flight.className = "flying";
  await Promise.all([
    move(hand, [{ transform: "none" }, { transform: reach }], 350, "cubic-bezier(.72,0,.98,.48)"),
    move(flight, [
      { transform: "rotate(-3deg)" },
      { transform: "translate(" + (x - target.x) + "px," + (y - target.y) + "px) rotate(9deg) scale(.5,.91)" }
    ], 350, "ease-in"),
  ]);
  flight.className = "";
  return contact;
}

async function retract(contact) {
  const grip = center($(".grip i"));
  const snatch = "translate(" + (contact.x - grip.x) + "px," + (contact.y - grip.y) + "px)";
  await move(hand, [
    { transform: snatch + " rotate(7deg)" },
    { transform: snatch + " rotate(-4deg)", offset: .12 },
    { transform: "translate(-3%, 2%) rotate(-5deg)", offset: .7 },
    { transform: "none" }
  ], 490);
}

async function pick(item, card) {
  if (stage.dataset.state !== "pick") return;
  selected = item;
  const target = center(card);
  setState("grab", item.title);
  picker.inert = true;
  $("img", flight).src = item.src;
  original.src = item.src;
  original.alt = item.title;
  $(".grip").style.setProperty("--invoice", 'url("' + item.src + '")');
  picker.style.opacity = 0;
  const contact = await reachFor(target);
  picker.hidden = true;
  hand.classList.add("closed");
  await retract(contact);
  showScanner();
}

function showScanner() {
  const item = selected;
  output.hidden = true;
  hand.hidden = false;
  hand.classList.add("closed");
  machine.hidden = false;
  const localUpload = item.live && location.protocol === "file:";
  processButton.disabled = localUpload;
  $("#back").hidden = false;
  lcd.textContent = "Fine-tuned Qwen3.5-35B-A3B";
  const cached = result.hasChildNodes();
  $("#process span").textContent = cached ? "View" : "Process";
  processButton.setAttribute("aria-label", cached ? "View previous result" : "Process invoice");
  const action = cached ? "View the previous result" :
    item.live ? "Send this image to the live model" : "Replay the model’s recorded prediction";
  setState("ready", localUpload ? "Live processing requires the hosted Hugging Face Space." : item.title + " · " + action);
  (localUpload ? $("#back") : processButton).focus({ preventScroll: true });
}

async function throwInvoice() {
  const reverse = stage.dataset.state === "rewind";
  const start = center($(".grip i")), end = center($("#slot"));
  start.x += hand.clientWidth * .08;
  const dx = end.x - start.x, dy = end.y - start.y;
  const windUp = () => move(hand, [
    { transform: "none" }, { transform: "translate(-9%, 4%) rotate(-9deg)", offset: .6 },
    { transform: "translate(8%, -4%) rotate(5deg)" }
  ], 310, "ease-in");
  if (!reverse) await windUp();
  placeFlight(start);
  flight.className = "flying";
  hand.classList.remove("closed");
  await Promise.all([
    move(hand, [{ transform: "translate(8%, -4%)" }, { transform: "translateX(-104%)" }], 520, "ease-in"),
    move(flight, [
      { transform: "rotate(-10deg) scale(.45,.88)" },
      { transform: "translate(" + dx * .55 + "px," + (dy - 75) + "px) rotate(27deg) scale(.69,.58)", offset: .47 },
      { transform: "translate(" + dx + "px," + (dy - 39) + "px) rotate(-5deg) scale(.58,.42)", offset: .8 },
      { transform: "translate(" + dx + "px," + dy + "px) scale(.56,0)" }
    ], 520, "linear")
  ]);
  flight.className = "";
  if (reverse) {
    hand.classList.add("closed");
    await windUp();
  } else hand.hidden = true;
  $("#arm").style.transform = "";
}

processButton.onclick = async () => {
  if (stage.dataset.state !== "ready") return;
  processButton.disabled = true;
  $("#back").hidden = true;
  setState("throw", selected.title);
  await throwInvoice();
  if (result.hasChildNodes()) {
    showOutput();
    return;
  }
  setState("scan", selected.live ? "Running on one H200. A cold start can take 3–4 minutes." : "Reading the recorded model output…");
  result.className = "";
  try {
    let view;
    if (selected.live) {
      view = await liveView(selected.src);
    } else {
      lcd.textContent = "Extracting fields…";
      if (!REDUCED) await sleep(1450);
      view = {
        title: selected.title, ours: parsedOf(selected.ours), base: parsedOf(selected.base),
        baseRaw: rawOf(selected.base), gold: selected.gold.label || selected.gold, outcome: selected.outcome,
      };
    }
    renderResultScreen(view);
  } catch (error) {
    result.innerHTML = '<h3>Unable to process the invoice</h3><p>' + esc(error.message) + '</p><p>Rewind to try a recorded sample.</p>';
  }
  showOutput();
};

function showOutput() {
  machine.hidden = true;
  output.hidden = false;
  setState("result", "Inspect the original and compare it with the extracted fields.");
  screen.scrollTop = 0;
  screen.focus({ preventScroll: true });
}

async function reset() {
  if (!["ready", "result"].includes(stage.dataset.state)) return;
  const replay = !output.hidden;
  setState("rewind");
  if (replay && !REDUCED) {
    await sleep(140);
    output.hidden = true;
    machine.hidden = false;
    await sleep(145);
    hand.hidden = false;
    hand.classList.add("closed");
    await throwInvoice();
    machine.hidden = true;
    picker.hidden = false;
    const target = center($(".card[aria-current=true]", deck));
    await retract(contactPoint(target));
    hand.classList.remove("closed");
    await reachFor(target);
  }
  machine.hidden = true;
  output.hidden = true;
  hand.hidden = false;
  hand.classList.remove("closed");
  $("#arm").style.transform = "";
  picker.hidden = false;
  picker.inert = false;
  picker.style.opacity = "";
  result.replaceChildren();
  original.removeAttribute("src");
  $("img", flight).removeAttribute("src");
  $("#lens").style.backgroundImage = "";
  $(".grip").style.removeProperty("--invoice");
  selected = null;
  if (replay && !REDUCED) await sleep(170);
  setState("pick");
  browse(current, true);
}
steps[0].onclick = $("#rewind").onclick = $("#back").onclick = reset;
steps[1].onclick = () => {
  if (stage.dataset.state === "pick") $("#choose").click();
  else if (stage.dataset.state === "result") showScanner();
};
steps[2].onclick = () => processButton.click();

$("#document").onclick = () => openLightbox(selected.image || selected.src, selected.title, selected.gold?.label || selected.gold);
$("#document").addEventListener("pointermove", e => {
  const r = original.getBoundingClientRect(), lens = $("#lens");
  const x = e.clientX - r.left, y = e.clientY - r.top;
  lens.style.left = x + "px";
  lens.style.top = y + "px";
  if (!lens.style.backgroundImage) lens.style.backgroundImage = 'url("' + original.src + '")';
  lens.style.backgroundSize = r.width * 2.4 + "px " + r.height * 2.4 + "px";
  lens.style.backgroundPosition = (lens.clientWidth / 2 - x * 2.4) + "px " + (lens.clientHeight / 2 - y * 2.4) + "px";
});

function verdictList(wrong) {
  const critical = wrong.filter((f) => CRITICAL.includes(f) || f === "document_type");
  const other = wrong.filter((f) => !critical.includes(f));
  return { critical, other };
}

function fieldRow(field, ours, gold, base, outcome, live) {
  const value = get(ours, field.path);
  const goldValue = gold ? get(gold, field.path) : undefined;
  const paths = field.verdicts || [field.path];
  const critical = CRITICAL.includes(field.path);
  let body;
  if (field.kind === "tax") body = taxTable(value);
  else if (field.kind === "lines") body = linesTable(value);
  else body = `<span class="v">${esc(fieldText(field, value))}</span>`;
  let mark = "", cmp = "", rowClass = "";
  if (!live && !field.unscored) {
    const oursWrong = paths.some((p) => outcome.ours_wrong_fields.includes(p));
    mark = oursWrong ? `<span class="mark bad">✗ expected ${esc(compactValue(field, goldValue))}</span>` : `<span class="mark" aria-label="right">✓</span>`;
    if (oursWrong) rowClass = " ours-wrong";
    const baseValue = base ? get(base, field.path) : undefined;
    const baseWrong = paths.some((p) => outcome.base_wrong_fields.includes(p));
    if (!base) cmp = `<div class="cmp bad"><span class="tag">BASE ✗</span><span class="bv">no valid JSON object</span></div>`;
    else if (baseWrong && field.kind === "tax" && Array.isArray(baseValue) && baseValue.length) {
      rowClass += " base-wrong";
      cmp = `<div class="cmp bad"><span class="tag">BASE ✗</span>wrong cells marked, the label's value below${taxTable(baseValue, goldValue)}</div>`;
    } else if (baseWrong) {
      rowClass += " base-wrong";
      cmp = `<div class="cmp bad"><span class="tag">BASE ✗</span><span class="bv">${esc(compactValue(field, baseValue))}</span>` +
        (oursWrong ? "" : ` <span class="gold">→ expected ${esc(compactValue(field, goldValue))}</span>`) + "</div>";
    } else {
      const same = JSON.stringify(baseValue) === JSON.stringify(value);
      cmp = `<div class="cmp ok"><span class="tag">BASE ✓</span>${same ? "same answer" : esc(compactValue(field, baseValue))}</div>`;
    }
  } else if (!live && field.unscored && base) {
    cmp = `<div class="cmp na">Not scored by doc_exact. Base wrote ${(get(base, "lines") || []).length} lines, the label has ${(goldValue || []).length}.</div>`;
  }
  const key = critical ? `<i class="key" title="Critical for doc_exact"></i>` : "";
  const slot = mark ? `<span class="mark-slot">${mark}</span>` : "";
  const table = field.kind === "tax" || field.kind === "lines";
  return `<div class="f${rowClass}"><dt>${key}${esc(field.label)}${table ? slot : ""}</dt><dd>${body}${table ? "" : slot}${cmp}</dd></div>`;
}

function renderResultScreen(view) {
  const { title, ours, gold, base, outcome, raw, baseRaw, live } = view;
  const visible = FIELDS.filter((f) => !f.optional || [ours, gold].some((o) => o && get(o, f.path) != null) ||
    (outcome && outcome.base_wrong_fields.includes(f.path)));
  const rows = ours ? visible.map((f) => fieldRow(f, ours, gold, base, outcome, live)).join("") : "";
  let verdicts = "";
  if (!live) {
    const o = verdictList(outcome.ours_wrong_fields), b = verdictList(outcome.base_wrong_fields);
    const card = (who, ok, v, cls) => `<div class="verdict-card ${ok ? "ok" : "bad"} ${cls}"><b>${who}: ${ok ? "document right ✓" : "document wrong ✗"}</b>` +
      (v.critical.length ? `Critical field${v.critical.length > 1 ? "s" : ""} wrong: ${esc(v.critical.join(", "))}. ` : "All critical fields right. ") +
      (v.other.length ? `Also wrong: ${esc(v.other.join(", "))}.` : "") + "</div>";
    // A base answer with no JSON object fails every field; say why instead of listing them all.
    const trimmed = (baseRaw || "").trim();
    const broken = `<div class="verdict-card bad base-card"><b>Base model: document wrong ✗</b>Its answer is not a valid JSON object` +
      (/[}`]$/.test(trimmed) ? "" : `: it stops mid-object after ${trimmed.length.toLocaleString("en")} characters`) + ", so no field can be read.</div>";
    verdicts = `<div class="verdicts">${card("SpeedyOCR", outcome.ours_doc_exact, o, "")}${base ? card("Base model", outcome.base_doc_exact, b, "base-card") : broken}</div>`;
  }
  const oursJson = ours ? JSON.stringify(ours, null, 2) : raw || "";
  result.innerHTML = `
    <div class="res-head">
      <h3 class="res-title">${esc(title)}</h3>
      ${live ? `<span class="badge ok">live answer</span>` : `<span class="badge ${outcome.ours_doc_exact ? "ok" : "bad"}">doc_exact ${outcome.ours_doc_exact ? "✓" : "✗"}</span>`}
    </div>
    <div class="toolbar">
      <div class="seg" role="group" aria-label="View">
        <button type="button" aria-pressed="true" data-view="fields">Fields</button>
        <button type="button" aria-pressed="false" data-view="json">JSON</button>
      </div>
      ${live ? "" : `<button type="button" class="switch" role="switch" aria-checked="false" id="cmp-switch"><span class="knob"></span>Compare base</button>`}
    </div>
    ${verdicts}
    <dl class="fields" data-pane="fields">${rows || `<p>The model's answer is not a JSON object. The raw answer is under JSON.</p>`}</dl>
    <div class="json-view" data-pane="json" hidden>
      ${live ? "" : `<div class="base-col"><h4>Base model, raw answer</h4><pre>${highlight(baseRaw)}</pre></div>`}
      <div><h4>${live ? "Raw answer" : "SpeedyOCR, JSON"}</h4><pre>${ours ? highlight(oursJson) : esc(oursJson)}</pre></div>
    </div>
    <p class="res-note">${live ? "Live output of the fine-tuned model on your image. No label exists, so nothing is scored." :
      "Precomputed: both models ran on this synthetic document with identical settings (prompt v4, 3.2 MP, greedy). ✓ and ✗ are the frozen scorer's per-field verdicts; the orange dot marks a field doc_exact needs."}</p>
    `;
  $$(".seg button", result).forEach((b) => b.addEventListener("click", () => {
    $$(".seg button", result).forEach((x) => x.setAttribute("aria-pressed", x === b));
    $$("[data-pane]", result).forEach((p) => (p.hidden = p.dataset.pane !== b.dataset.view));
    result.classList.toggle("json-mode", b.dataset.view === "json");
  }));
  const sw = $("#cmp-switch", result);
  if (sw) {
    sw.addEventListener("click", () => {
      const on = sw.getAttribute("aria-checked") !== "true";
      sw.setAttribute("aria-checked", on);
      result.classList.toggle("compare", on);
      const wrong = $(".f.base-wrong", result);
      if (on && wrong && !result.classList.contains("json-mode")) {
        screen.scrollTo({ top: wrong.offsetTop - 120, behavior: REDUCED ? "auto" : "smooth" });
      }
    });
  }
}

// ---------------------------------------------------------------- live mode

const MAX_PIXELS = 3211264; // the budget the model trained at; the image is downscaled here, so less data leaves the browser

function downscaled(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, Math.sqrt(MAX_PIXELS / (img.naturalWidth * img.naturalHeight)));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.naturalWidth * scale);
      canvas.height = Math.round(img.naturalHeight * scale);
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(img.src);
      resolve(canvas.toDataURL("image/jpeg", 0.92));
    };
    img.onerror = () => {
      URL.revokeObjectURL(img.src);
      reject(new Error("Choose a JPEG, PNG or WebP file."));
    };
    img.src = URL.createObjectURL(file);
  });
}

async function liveView(dataUrl) {
  const started = Date.now();
  const elapsed = () => Math.floor((Date.now() - started) / 1000);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15 * 60 * 1000);
  const timer = setInterval(() => { lcd.textContent = "Processing · " + elapsed() + " s"; }, 1000);
  lcd.textContent = "Sending image…";
  try {
    const response = await fetch(window.DEMO_URL + "/extract", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ media_type: "image/jpeg", image_b64: dataUrl.split(",")[1] }),
      signal: controller.signal,
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok || !body.call_id) throw new Error(body.detail || "The model did not accept the request.");
    while (true) {
      const poll = await fetch(window.DEMO_URL + "/result/" + body.call_id, { signal: controller.signal });
      if (poll.status === 200) {
        const answer = await poll.json();
        return { title: "Your image · " + elapsed() + " s", ours: extractJson(answer.text), raw: answer.text, live: true };
      }
      if (poll.status !== 202) throw new Error("The server answered HTTP " + poll.status);
      await sleep(4000);
    }
  } finally {
    clearInterval(timer);
    clearTimeout(timeout);
  }
}

if (location.protocol === "file:") {
  $("#own-dialog p").textContent = "This local preview can show the pickup animation. Only the hosted Space can send a file to the live model.";
}
$("#own-open").onclick = () => $("#own-dialog").showModal();
$("#own-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  try {
    const src = await downscaled(file);
    $("#own-dialog").close();
    await pick({ title: "Your invoice", src, live: true }, $(".card[aria-current=true]", deck));
  } catch (error) {
    alert("Could not read the image. " + error.message);
  }
});
$("#own-dialog label.btn").addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#own-file").click(); }
});

// ---------------------------------------------------------------- lightbox

function openLightbox(src, title, gold) {
  const body = $("#lb-body");
  body.className = `lb-body${gold ? "" : " single"}`;
  body.innerHTML = `<img src="${esc(src)}" alt="${esc(title)}">` +
    (gold ? `<div><h3>${esc(title)}</h3><p class="res-note">The label: what is printed on the document, nothing computed.</p><pre>${highlight(JSON.stringify(gold, null, 2))}</pre></div>` : "");
  $("#lightbox").showModal();
}
$("#lightbox").addEventListener("close", () => $("#lb-body").replaceChildren());
$("#lightbox").addEventListener("click", (e) => { if (e.target.id === "lightbox") e.target.close(); });

// ---------------------------------------------------------------- pipeline

function stack(parts) {
  const total = parts.reduce((s, p) => s + p[1], 0);
  return `<div class="stack">${parts.map(([label, n, color]) => `<span style="width:${(100 * n) / total}%;background:${color}" title="${esc(label)}: ${n.toLocaleString("en")}">${esc(label)}</span>`).join("")}</div>`;
}

// Mean training loss per step range of the final 35B run, from the run ledger (no per-step log is kept).
const LOSS_BINS = [[1, 10, 0.051], [11, 50, 0.0033], [101, 250, 0.002], [251, 500, 0.0016], [751, 1000, 0.0014]];
function lossSpark() {
  const W = 320, H = 120, P = 26, x = (s) => P + ((s - 1) / 999) * (W - P - 8), lo = Math.log10(0.001), hi = Math.log10(0.1);
  const y = (v) => 8 + (1 - (Math.log10(v) - lo) / (hi - lo)) * (H - P - 8);
  const segs = LOSS_BINS.map(([a, b, v]) => `<line x1="${x(a)}" x2="${x(b)}" y1="${y(v)}" y2="${y(v)}" stroke="#ff673b" stroke-width="5" stroke-linecap="round"/>` +
    `<text x="${(x(a) + x(b)) / 2}" y="${y(v) - 8}" text-anchor="middle" font-size="10" font-family="Inter, sans-serif" fill="#eee">${v}</text>`).join("");
  const grid = [0.1, 0.01, 0.001].map((v) => `<line x1="${P}" x2="${W - 4}" y1="${y(v)}" y2="${y(v)}" stroke="#454545"/><text x="${P - 4}" y="${y(v) + 3}" text-anchor="end" font-size="9" font-family="Inter, sans-serif" fill="#ccc">${v}</text>`).join("");
  const ticks = [1, 250, 500, 750, 1000].map((s) => `<text x="${x(s)}" y="${H - 6}" text-anchor="middle" font-size="9" font-family="Inter, sans-serif" fill="#ccc">${s}</text>`).join("");
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" role="img" aria-label="Mean training loss per step range, log scale: 0.051 in steps 1 to 10, down to 0.0014 in steps 751 to 1000">${grid}${segs}${ticks}</svg>`;
}

function ksBars() {
  const rows = [["Photo paper brightness", 0.61, 0.17], ["Photo lighting range", 0.67, 0.22], ["Digital sharpness", 0.46, 0.11], ["Scan tint", 0.59, 0.2]];
  return `<div class="ks">${rows.map(([label, a, b]) => `<div class="ks-row"><span>${label}</span><div class="ks-track"><i class="ks-from" style="width:calc(${a * 100}% - 4px)"></i><i class="ks-to" style="width:calc(${b * 100}% - 4px)"></i><span class="ks-label">${a} → ${b}</span></div></div>`).join("")}</div>
    <p class="viz-cap">KS distance between real and synthetic image statistics, before → after the v5 render (lower is closer).</p>`;
}

const STEPS = [
  {
    id: "gen", title: "Synthetic generator", sub: "32,000 docs",
    body: `<h3>A generator that knows Spanish tax law</h3><p>Each document is built in three independent steps: a semantic sample (sector, tax regime, valid NIF/CIF check digits, amounts that satisfy the schema's arithmetic exactly), one of 44 HTML layout families, and a render to digital, scan or phone photo.</p>
      <ul><li>The label is what is printed: a hidden column becomes <code>null</code>, not a computed value.</li><li>A legibility check measures the cap height of the total, number and tax ID and replaces any document a person could not read at the model's resolution.</li></ul>`,
    viz: () => `${stack([["digital", 12048, "#ff885d"], ["scan", 9650, "#e5c4a4"], ["photo", 10302, "#c2bfbb"]])}<p class="viz-cap">Channels: 12,048 digital · 9,650 scan · 10,302 photo</p>
      ${stack([["factura", 19606, "#ff885d"], ["ticket", 8024, "#e5c4a4"], ["Other", 2348, "#c2bfbb"], ["credit", 2022, "#eeeee9"]])}<p class="viz-cap">Types: 19,606 invoices · 8,024 receipts · 2,348 non-invoices · 2,022 credit notes</p>
      <div class="facts"><div class="fact"><b>44</b><span>layout families</span></div><div class="fact"><b>24.7 %</b><span>with 2+ VAT rates</span></div><div class="fact"><b>4</b><span>currencies</span></div></div>`,
  },
  {
    id: "real", title: "Realism discriminator", sub: "AUC 0.997",
    body: `<h3>Teach a probe to spot the fakes, then fix what it sees</h3><p>A logistic regression on SigLIP embeddings separated 1,349 real documents from 2,220 synthetic ones with AUC 0.997, even on grey-scale crops with whole template families held out (0.985). So the gap was texture and ink, not layout.</p>
      <ul><li>Synthetic photos were too bright, noisy and sharp, and not framed like a phone's.</li><li>Scans had no colour cast; digital renders used grey ink where real ones use black.</li><li>The v5 render fixed these. The probe can still tell real from synthetic, so we do not claim it was fooled.</li></ul>`,
    viz: ksBars,
  },
  {
    id: "mine", title: "Adversarial mining", sub: "2,000 hard cases",
    body: `<h3>Find where the model breaks, and make more of that</h3><p>We generated 3,000 documents across the v5 families and ran an earlier 9B checkpoint on them. It scored 91.5 % doc_exact overall, but 0 % on one app-summary family and 57 % on priced delivery notes.</p>
      <ul><li>Failure rates per family and per generator parameter set the mix of a 2,000-document hard slice.</li><li>It weights the failure categories also seen on real documents: tax tables, issuer identification, invoice numbers, totals, dates, scanned tickets.</li></ul>`,
    viz: () => `<div class="facts"><div class="fact"><b>3,000</b><span>probe documents</span></div><div class="fact"><b>91.5 %</b><span>earlier 9B overall</span></div><div class="fact"><b>0 %</b><span>its worst family</span></div><div class="fact"><b>2,000</b><span>hard cases in training</span></div></div>`,
  },
  {
    id: "sft", title: "Halo SFT on Modal", sub: "8×H200 · ~1 h",
    body: `<h3>One epoch, expert-parallel LoRA</h3><p>Halo 1.3.1's SFT trainer on Qwen3.5-35B-A3B, a mixture-of-experts VLM with about 3 B active parameters. LoRA on attention, GatedDeltaNet projections and the routed experts, with the vision tower and router frozen. The expert LoRA is merged on save, so vLLM serves it as a plain checkpoint.</p>
      <ul><li>Expert parallel 8 on 8×H200, batch 32, learning rate 1e-4 cosine, images up to 3.2 MP.</li><li>1,000 steps in 1.08 hours, about 55 USD.</li></ul>`,
    viz: () => `${lossSpark()}<p class="viz-cap">Mean training loss per step range (log scale), from the run ledger: 0.051 in steps 1–10, 0.0014 in steps 751–1000.</p>
      <div class="facts"><div class="fact"><b>EP8</b><span>expert parallel</span></div><div class="fact"><b>r 32</b><span>LoRA, alpha 64</span></div><div class="fact"><b>1.08 h</b><span>1,000 steps</span></div></div>`,
  },
  {
    id: "eval", title: "Eval", sub: "measured once",
    body: `<h3>A sealed real test, and a reproducible synthetic one</h3><p>realtest2 holds 137 legible real documents that fed no generator statistic, probe or choice of data, prompt or checkpoint. We measured it once, after the checkpoint was chosen.</p>
      <ul><li>The official eval is 300 synthetic documents from 10 template families no training split uses, scored by one command.</li><li>Contamination check against 25,556 training documents: 0 shared families, 0 identical labels, 0 near-duplicate images.</li></ul>`,
    viz: () => `<div class="facts"><div class="fact"><b>137</b><span>real held-out docs</span></div><div class="fact"><b>300</b><span>official eval docs</span></div><div class="fact"><b>3</b><span>seeds, spread 0.08 pt</span></div><div class="fact"><b>0</b><span>contamination hits</span></div></div>`,
  },
];

function buildPipeline() {
  const pipe = $("#pipe"), detail = $("#pipe-detail"), rotation = $("#rotation");
  const interval = 18000;
  pipe.style.setProperty("--interval", interval + "ms");
  let active = 0, visible = false, paused = REDUCED, timer;
  const schedule = () => {
    clearTimeout(timer);
    const playing = visible && !document.hidden && !paused;
    pipe.classList.toggle("playing", playing);
    rotation.textContent = paused ? "Play" : "Pause";
    rotation.setAttribute("aria-label", paused ? "Play training steps" : "Pause training steps");
    if (playing) timer = setTimeout(() => select((active + 1) % STEPS.length, false), interval);
  };
  STEPS.forEach((step, i) => {
    const b = document.createElement("button");
    b.setAttribute("role", "tab");
    b.id = `step-${step.id}`;
    b.setAttribute("aria-controls", "pipe-detail");
    b.innerHTML = `<span class="num">0${i + 1}</span><b>${step.title}</b><small>${step.sub}</small>`;
    b.addEventListener("click", () => select(i, true));
    pipe.appendChild(b);
  });
  const tabs = $$("button", pipe);
  const select = (i, focus) => {
    active = i;
    pipe.classList.remove("playing");
    tabs.forEach((b, j) => { b.setAttribute("aria-selected", i === j); b.tabIndex = i === j ? 0 : -1; });
    detail.setAttribute("aria-labelledby", `step-${STEPS[i].id}`);
    detail.innerHTML = `<div>${STEPS[i].body}</div><div class="viz">${STEPS[i].viz()}</div>`;
    detail.classList.remove("swap"); void detail.offsetWidth; detail.classList.add("swap");
    if (focus) tabs[i].focus({ preventScroll: true });
    const tab = tabs[i].getBoundingClientRect(), strip = pipe.getBoundingClientRect();
    if (tab.left < strip.left || tab.right > strip.right) {
      pipe.scrollBy({ left: tab.left - strip.left - (strip.width - tab.width) / 2, behavior: REDUCED ? "instant" : "smooth" });
    }
    schedule();
  };
  rotation.addEventListener("click", () => {
    paused = !paused;
    schedule();
  });
  document.addEventListener("visibilitychange", schedule);
  new IntersectionObserver(([entry]) => {
    visible = entry.intersectionRatio >= .2;
    schedule();
  }, { threshold: .2 }).observe(detail);
  arrowKeys(pipe, (i) => select(i, true));
  select(0, false);
}

function arrowKeys(list, onSelect) {
  list.addEventListener("keydown", (e) => {
    const buttons = $$("[role=tab]", list), i = buttons.indexOf(document.activeElement);
    if (i < 0) return;
    const next = e.key === "ArrowRight" ? (i + 1) % buttons.length : e.key === "ArrowLeft" ? (i - 1 + buttons.length) % buttons.length : -1;
    if (next >= 0) { e.preventDefault(); onSelect(next); }
  });
}

// ---------------------------------------------------------------- results

const pct = (v) => `${v.toFixed(1)} %`;
function buildResults() {
  const rt = Object.fromEntries(RESULTS.realtest2.map((r) => [r.metric, r]));
  const scan = RESULTS.channels.find((c) => c.channel === "scan");
  const off = RESULTS.official;
  const kpi = (big, was, text) => `<div class="kpi"><span class="big">${big}</span><span class="was">${was}</span><p>${text}</p></div>`;
  $("#kpis").innerHTML =
    kpi(pct(rt.doc_exact.ours), `from ${pct(rt.doc_exact.base)}`, "of 137 never-seen real invoices with every critical field right") +
    kpi(pct(rt.json_valid.ours), `from ${pct(rt.json_valid.base)}`, "valid JSON that matches the schema, same real set") +
    kpi(pct(scan.ours), `from ${pct(scan.base)}`, `on the ${scan.n} scanned documents, the biggest jump`) +
    kpi(pct(off.ours.mean), `from ${pct(off.base.mean)}`, "official eval: 300 synthetic docs, held-out layouts, 3 seeds");

  const bars = RESULTS.realtest2.map((r) => {
    const neg = r.delta.trim().startsWith("−");
    return `<div class="bar-row"><span class="lbl">${esc(r.metric)}</span><div class="bar-pair">
      <div class="bar base" title="Base ${r.base}"><i style="--v:${r.base / 100}"></i></div>
      <div class="bar ours" title="Ours ${r.ours}"><i style="--v:${r.ours / 100}"></i></div></div>
      <span class="bar-vals">${r.base} → <span class="o">${r.ours}</span><span class="d ${neg ? "neg" : ""}">${esc(r.delta.replace(/\s*\[.*$/, ""))} <span>${esc((r.delta.match(/\[.*\]/) || [""])[0])}</span></span></span></div>`;
  }).join("");
  const chans = RESULTS.channels.map((c) => `<div class="chan"><div class="chan-bars">
      <div class="b" style="--v:${c.base / 100}"><i></i><em>${c.base}</em></div>
      <div class="o" style="--v:${c.ours / 100}"><i></i><em>${c.ours}</em></div></div>
      <div class="chan-name">${esc(c.channel)}<small>n = ${c.n}</small></div></div>`).join("");
  $("#res-real").innerHTML = `<div class="res-grid"><div><h3>realtest2: 137 real documents, measured once</h3>
      <div class="legend"><span>Qwen3.5-35B-A3B base</span><span class="lo">SpeedyOCR</span><span class="interval">delta [95 % CI], paired</span></div>
      <div class="bars">${bars}</div></div>
    <div><h3>doc_exact by channel (%)</h3><div class="legend"><span>base</span><span class="lo">ours</span></div><div class="chan-cols">${chans}</div>
      <p class="note">Not everything improved. Invoice-number accuracy fell 3.6 points; the interval includes zero, but it is the field to watch. Ours also sent 2 real invoices to <code>no_factura</code>, where the base sent none.</p></div></div>`;

  $("#res-official").innerHTML = `<div class="res-grid"><div><h3>Official eval: 300 synthetic documents, 10 held-out layout families</h3>
      <div class="big-compare"><span class="from">${pct(off.base.mean)}</span><span class="arrow">→</span><span class="to">${pct(off.ours.mean)}</span></div>
      <p>Mean doc_exact over three seeds, one H200 each, prompt v4, 3.2 MP, greedy decoding. Reproduce it with one command: <code>bash competition/eval/run.sh</code>.</p>
      <div class="seeds">${off.base.seeds.map((s, i) => `<span>base seed ${i}: ${s}</span>`).join("")}${off.ours.seeds.map((s, i) => `<span style="background:var(--tint)">ours seed ${i}: ${s}</span>`).join("")}</div></div>
    <div><h3>Paired on seed 0</h3><div class="facts"><div class="fact"><b>+14.1</b><span>points [+10.4, +18.1]</span></div><div class="fact"><b>43 vs 1</b><span>docs right only with ours vs only with base</span></div><div class="fact"><b>0</b><span>shared families with training</span></div></div>
      <p class="note">Synthetic results flatter any model trained on the same generator. That is why the headline is the real, sealed set.</p></div></div>`;

  const dev = [...RESULTS.dev].sort((a, b) => a.value - b.value);
  const devBars = dev.map((d) => `<div class="bar-row"><span class="lbl">${esc(d.label)}</span><div class="bar-pair"><div class="bar ${d.kind}"><i style="--v:${d.value / 100}"></i></div></div><span class="bar-vals ${d.kind === "ours" ? "o" : ""}">${pct(d.value)}</span></div>`).join("");
  $("#res-dev").innerHTML = `<div class="res-grid"><div><h3>doc_exact on the real development set, 140 documents</h3>
      <div class="legend"><span>open base model</span><span class="lo">SpeedyOCR</span><span class="la">hosted API model</span></div><div class="bars">${devBars}</div></div>
    <div><h3>Honest reading</h3><p>We chose checkpoints on this set, so it favours our models, and the base and hosted rows used the previous prompt.</p>
      <p class="note">The best hosted API model is still ahead, by 10.1 points. The gap is not in the header fields, where ours is within about 4 points on each; it is in line items and arithmetic. SpeedyOCR runs on one GPU you control, so documents never leave your hardware.</p></div></div>`;

  const tabs = $$("#result-tabs [role=tab]");
  const choose = (i, focus) => {
    tabs.forEach((t, j) => { t.setAttribute("aria-selected", i === j); t.tabIndex = i === j ? 0 : -1; $(`#${t.getAttribute("aria-controls")}`).hidden = i !== j; });
    const panel = $(`#${tabs[i].getAttribute("aria-controls")}`);
    requestAnimationFrame(() => panel.classList.add("shown"));
    if (focus) tabs[i].focus();
  };
  tabs.forEach((t, i) => t.addEventListener("click", () => choose(i, false)));
  arrowKeys($("#result-tabs"), (i) => choose(i, true));
  const observer = new IntersectionObserver((entries) => entries.forEach((e) => {
    if (e.isIntersecting) { e.target.classList.add("shown"); observer.unobserve(e.target); }
  }), { threshold: 0 });
  observer.observe($("#res-real"));
}

// ---------------------------------------------------------------- data explorer

const LOOKS = {
  digital: { filter: "none", transform: "none", grain: 0, text: "A clean render, as a PDF prints." },
  scan: { filter: "grayscale(.35) contrast(1.25) sepia(.18) blur(.35px)", transform: "rotate(.9deg)", grain: 0.55, text: "A flat-bed scan: ink spread, grey cast, a slight skew." },
  photo: { filter: "brightness(.82) contrast(.92) sepia(.28) blur(.55px)", transform: "perspective(700px) rotateX(10deg) rotateZ(-5deg) scale(.9)", grain: 0.35, text: "A phone photo: perspective, uneven light, paper tint." },
};

function buildData() {
  const sample = examples.find((e) => e.id === "fresh_eval-9001-000074") || examples[0];
  $("#degrade").innerHTML = `<div class="degrade-view"><img src="docs/${stemOf(sample.image)}.webp" alt="A synthetic digital invoice, shown with a simulated degradation" loading="lazy"><div class="grain"></div></div>
    <div><h3>One document, three channels</h3><p id="look-text">${LOOKS.digital.text}</p>
      <div class="seg" role="group" aria-label="Render channel">${Object.keys(LOOKS).map((k, i) => `<button type="button" aria-pressed="${i === 0}" data-look="${k}">${CHANNEL[k]}</button>`).join("")}</div>
      <small>A CSS imitation of the generator's degradation step, for illustration. The real one also adds JPEG artefacts, noise, blur, skew, lighting and phone framing.</small></div>`;
  $$("#degrade [data-look]").forEach((b) => b.addEventListener("click", () => {
    const look = LOOKS[b.dataset.look];
    $$("#degrade [data-look]").forEach((x) => x.setAttribute("aria-pressed", x === b));
    const img = $("#degrade img");
    img.style.filter = look.filter;
    img.style.transform = look.transform;
    $("#degrade .grain").style.opacity = look.grain;
    $("#look-text").textContent = look.text;
  }));

  const gallery = $("#gallery");
  examples.forEach((e) => {
    const meta = e.metadata || {};
    const tile = document.createElement("button");
    tile.className = "tile";
    tile.dataset.channel = meta.channel;
    const kind = DOC_TYPE[meta.document_type] || meta.document_type;
    tile.setAttribute("aria-label", `${kind}, ${meta.channel}, family ${meta.template_family}. Open with its label`);
    tile.innerHTML = `<img src="thumbs/${stemOf(e.image)}.webp" alt="" loading="lazy" decoding="async"><span><b>${esc(kind)}</b>${esc(meta.channel)} · ${esc(meta.template_family)}</span>`;
    tile.addEventListener("click", () => openLightbox(e.image, `${kind}, ${meta.channel}`, e.gold.label || e.gold));
    gallery.appendChild(tile);
  });
  $$("#chips button").forEach((b) => b.addEventListener("click", () => {
    $$("#chips button").forEach((x) => x.setAttribute("aria-pressed", x === b));
    $$(".tile", gallery).forEach((t) => (t.hidden = b.dataset.channel !== "all" && t.dataset.channel !== b.dataset.channel));
  }));
}

// ---------------------------------------------------------------- boot

buildPipeline();
buildResults();
buildDeck();
buildData();
