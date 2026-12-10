// Builds the two submission decks: Solution Presentation (5 slides) and Scalability Approach (3 slides).
const path = require("path");
const pptxgen = require("pptxgenjs");
const React = require("react");
const ReactDOMServer = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const OUT = process.argv[2] || ".";
const THEME = {
  name: "Marico Agent", headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: "0F172A", lt1: "FFFFFF", dk2: "06352B", lt2: "EEF5F1", accent1: "0B7A5C", accent2: "D97706",
            accent3: "1E48C8", accent4: "5B6B80", accent5: "8FDDBF", accent6: "B42318", hlink: "0B7A5C", folHlink: "075E47" },
};
const HEX = THEME.colors;

async function icon(Comp, color = "FFFFFF") {
  const svg = ReactDOMServer.renderToStaticMarkup(React.createElement(Comp, { color: "#" + color, size: 256 }));
  const buf = await sharp(Buffer.from(svg)).resize(256, 256).png().toBuffer();
  return "image/png;base64," + buf.toString("base64");
}

function newDeck(title) {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_WIDE";            // 13.33 x 7.5 in
  pres.title = title; pres.author = "Giridharan P"; pres.company = "Marico AI Sales Agent";
  pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
  const C = pres.SchemeColor;
  pres.defineSlideMaster({
    title: "DARK_TITLE", background: { color: C.text2 },
    objects: [
      { placeholder: { options: { name: "title", type: "title", x: 0.7, y: 1.5, w: 11.9, h: 1.3, fontSize: 44, bold: true, color: C.background1, fontFace: THEME.headFontFace, valign: "bottom", align: "left", margin: 0 }, text: "" } },
      { placeholder: { options: { name: "body", type: "body", x: 0.7, y: 2.95, w: 11.0, h: 1.1, fontSize: 20, color: C.accent5, valign: "top", margin: 0 }, text: "" } },
      { text: { text: "Giridharan P \u00b7 2025201030 \u00b7 MTech CSE, PG2 \u00b7 Marico AI Sales Agent", options: { x: 0.7, y: 6.85, w: 10, h: 0.35, fontSize: 11, color: C.accent5, margin: 0 } } },
    ],
  });
  pres.defineSlideMaster({
    title: "CONTENT", background: { color: C.background1 },
    objects: [
      { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.85, fontSize: 32, bold: true, color: C.text2, fontFace: THEME.headFontFace, valign: "middle", align: "left", margin: 0 }, text: "" } },
      { text: { text: "Giridharan P \u00b7 2025201030 \u00b7 MTech CSE, PG2 \u00b7 Marico AI Sales Agent", options: { x: 0.6, y: 7.0, w: 10, h: 0.3, fontSize: 10, color: C.accent4, margin: 0 } } },
    ],
    slideNumber: { x: 12.2, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: HEX.accent4, align: "right" },
  });
  return { pres, C };
}

// ---------------------------------------------------------------- shared drawing helpers
async function iconCircle(slide, pres, C, Comp, x, y, d, fill, name) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: fill }, line: { color: fill }, objectName: name + " circle" });
  const p = d * 0.24;
  slide.addImage({ data: await icon(Comp), x: x + p, y: y + p, w: d - 2 * p, h: d - 2 * p, altText: name, objectName: name + " icon" });
}
function card(slide, pres, C, x, y, w, h, name, fill) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fill || C.background2 }, line: { color: fill || C.background2 }, objectName: name });
}
function arrow(slide, pres, C, x1, y1, x2, y2, name) {
  slide.addShape(pres.shapes.LINE, { x: x1, y: y1, w: x2 - x1, h: y2 - y1, line: { color: C.accent4, width: 1.75, endArrowType: "triangle" }, objectName: name });
}
function link(slide, pres, C, ax, ay, bx, by, name) {
  const [L, R] = ax <= bx ? [[ax, ay], [bx, by]] : [[bx, by], [ax, ay]];
  slide.addShape(pres.shapes.LINE, { x: L[0], y: Math.min(L[1], R[1]), w: R[0] - L[0], h: Math.abs(R[1] - L[1]), flipV: L[1] > R[1],
    line: { color: C.accent5, width: 1.5 }, objectName: name });
}
async function cover(pres, C, section, deckName, covers) {
  const s = pres.addSlide({ masterName: "DARK_TITLE", sectionTitle: section });
  await iconCircle(s, pres, C, fa.FaRobot, 0.7, 0.75, 0.85, C.accent1, "Agent");
  s.addText("Marico AI Sales Agent", { placeholder: "title" });
  s.addText([{ text: deckName, options: { bold: true, breakLine: true } }, { text: covers }], { placeholder: "body" });
  card(s, pres, C, 0.7, 4.5, 5.6, 1.85, "Author card", "0B4A3B");
  text(s, "Giridharan P", { x: 1.0, y: 4.7, w: 5.1, h: 0.55, fontSize: 26, bold: true, color: C.background1, fontFace: THEME.headFontFace, objectName: "Author name" });
  text(s, [
    { text: "Roll No. 2025201030", options: { breakLine: true } },
    { text: "MTech CSE, PG2" },
  ], { x: 1.0, y: 5.3, w: 5.1, h: 0.9, fontSize: 17, color: C.accent5, paraSpaceAfter: 4, objectName: "Author details" });
  text(s, "Build Challenge submission", { x: 6.8, y: 5.95, w: 5.8, h: 0.4, fontSize: 14, color: C.accent5, align: "right", objectName: "Submission label" });
  return s;
}
function text(slide, str, o) { slide.addText(str, { isTextBox: true, margin: 0, valign: "top", ...o }); }

// ================================================================ SOLUTION PRESENTATION (5 slides)
async function solutionDeck() {
  const { pres, C } = newDeck("Marico AI Sales Agent: Solution");
  pres.addSection({ title: "Solution" });

  await cover(pres, C, "Solution", "Solution Presentation", "Solution architecture, technology stack and key integrations");
  // 1. what it is
  let s = pres.addSlide({ masterName: "DARK_TITLE", sectionTitle: "Solution" });
  s.addText("What we built", { placeholder: "title" });
  s.addText("An AI telecaller that phones every General Trade retailer in their own language, recommends what to reorder, and books a verified order with their distributor", { placeholder: "body" });
  const stats = [["11", "languages, incl. English, in speech and text"], ["19", "guarded tools: the only way the agent can act"], ["56/56", "test call scenarios pass, incl. 20 regional-language calls"], ["2", "agent modes: offline rule engine and LLM agent"]];
  stats.forEach(([v, l], i) => {
    const x = 0.7 + i * 3.0;
    card(s, pres, C, x, 4.55, 2.75, 1.85, "Stat card " + (i + 1), "0B4A3B");
    text(s, v, { x: x + 0.25, y: 4.7, w: 2.3, h: 0.75, fontSize: 40, bold: true, color: C.accent5, fontFace: THEME.headFontFace, objectName: "Stat value " + (i + 1) });
    text(s, l, { x: x + 0.25, y: 5.5, w: 2.3, h: 0.8, fontSize: 14, color: C.background1, objectName: "Stat label " + (i + 1) });
  });
  s.addNotes("The agent calls a retailer, verifies who answered, pitches from purchase history, checks distributor stock, makes one cross-sell, reads the order back and books it only after an explicit yes. Built on the challenge's synthetic data: 100 retailers, 20 SKUs, 10 distributors, 15 states.");

  // 2. architecture
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("Solution architecture: the LLM talks, code decides", { placeholder: "title" });
  const boxes = [
    [fa.FaPhoneAlt, "Retailer call", "Phone call, simulated in a browser console for the prototype"],
    [fa.FaMicrophone, "Voice layer", "Speech-to-text, text-to-speech, end-of-turn detection, barge-in"],
    [fa.FaComments, "Conversation", "Rule engine or LLM agent with function calling, language follows the retailer"],
    [fa.FaShieldAlt, "Tools layer", "19 tools; each one checks the business rules before it acts"],
    [fa.FaDatabase, "Data & systems", "Stock, prices, history, order records for the distributor"],
  ];
  const bw = 2.1, gap = 0.4;
  for (let i = 0; i < boxes.length; i++) {
    const [Ic, t, b] = boxes[i]; const x = 0.6 + i * (bw + gap);
    const fill = i === 3 ? "DFF1E8" : HEX.lt2;
    card(s, pres, C, x, 1.45, bw, 2.55, "Layer " + t, fill);
    await iconCircle(s, pres, C, Ic, x + 0.2, 1.65, 0.6, i === 3 ? C.accent2 : C.accent1, t);
    text(s, t, { x: x + 0.2, y: 2.4, w: bw - 0.4, h: 0.4, fontSize: 16, bold: true, color: C.text2, objectName: t + " title" });
    text(s, b, { x: x + 0.2, y: 2.8, w: bw - 0.4, h: 1.15, fontSize: 13, color: C.text1, objectName: t + " text" });
    if (i < boxes.length - 1) arrow(s, pres, C, x + bw + 0.05, 2.72, x + bw + gap - 0.05, 2.72, "Arrow " + (i + 1));
  }
  text(s, "Why this split", { x: 0.6, y: 4.35, w: 5.6, h: 0.4, fontSize: 18, bold: true, color: C.text2, fontFace: THEME.headFontFace, objectName: "Why heading" });
  text(s, [
    { text: "Language, tone, objections and switching languages mid-call are what a language model does well", options: { bullet: true, breakLine: true } },
    { text: "Stock, price, units and confirmation cost money when wrong, so plain code decides them", options: { bullet: true, breakLine: true } },
    { text: "Both agent modes share the same tools, so swapping the LLM never changes a business rule", options: { bullet: true } },
  ], { x: 0.6, y: 4.8, w: 5.6, h: 1.9, fontSize: 14, color: C.text1, paraSpaceAfter: 6, objectName: "Why bullets" });
  text(s, "Rules the agent cannot break", { x: 6.7, y: 4.35, w: 6, h: 0.4, fontSize: 18, bold: true, color: C.text2, fontFace: THEME.headFontFace, objectName: "Rules heading" });
  const rules = ["Never above distributor stock", "Exact SKU and unit, or it asks", "Billing price only, no discounts", "Read back before confirming", "Explicit “yes” to book", "Identity before any details", "Do-Not-Call always honoured", "Human handover on any failure"];
  for (let i = 0; i < rules.length; i++) {
    const x = 6.7 + (i % 2) * 3.05, y = 4.85 + Math.floor(i / 2) * 0.47;
    card(s, pres, C, x, y, 2.9, 0.38, "Rule " + (i + 1), HEX.lt2);
    s.addImage({ data: await icon(fa.FaCheckCircle, HEX.accent1), x: x + 0.1, y: y + 0.08, w: 0.22, h: 0.22, altText: "check", objectName: "Rule check " + (i + 1) });
    text(s, rules[i], { x: x + 0.42, y: y + 0.02, w: 2.45, h: 0.34, fontSize: 12.5, color: C.text1, valign: "middle", objectName: "Rule text " + (i + 1) });
  }
  s.addNotes("Every business action goes through agent/tools.py. A unit test shows a model trying to exceed stock, order in boxes and confirm without a read-back; all three are refused by the tools.");

  // 3. call flow
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("A call, end to end", { placeholder: "title" });
  const steps = [
    ["Verify", "Confirms it is the right shop before saying anything about its business"],
    ["Pitch", "“20 last time, same again?” from purchase history and order cycle"],
    ["Capture", "Exact SKU, quantity and unit; understands “darjan”, Tamil numbers, packs"],
    ["Check stock", "Caps at distributor stock; offers a like-for-like substitute"],
    ["Cross-sell", "One suggestion with a factual reason, offered once"],
    ["Read back", "Every line and the total, then waits for an explicit yes"],
    ["Book", "Order record sent to the distributor; stock reserved"],
  ];
  const sw = 12.1 / steps.length;
  s.addShape(pres.shapes.LINE, { x: 0.6 + sw / 2, y: 1.85, w: sw * (steps.length - 1), h: 0, line: { color: C.accent5, width: 2.5 }, objectName: "Timeline" });
  steps.forEach(([t, b], i) => {
    const cx = 0.6 + i * sw + sw / 2;
    s.addShape(pres.shapes.OVAL, { x: cx - 0.33, y: 1.52, w: 0.66, h: 0.66, fill: { color: i === steps.length - 1 ? C.accent2 : C.accent1 }, line: { color: C.background1, width: 2 }, objectName: "Step circle " + (i + 1) });
    text(s, String(i + 1), { x: cx - 0.33, y: 1.52, w: 0.66, h: 0.66, fontSize: 18, bold: true, color: C.background1, align: "center", valign: "middle", objectName: "Step number " + (i + 1) });
    text(s, t, { x: cx - sw / 2 + 0.08, y: 2.32, w: sw - 0.16, h: 0.38, fontSize: 15, bold: true, color: C.text2, align: "center", objectName: "Step title " + (i + 1) });
    text(s, b, { x: cx - sw / 2 + 0.1, y: 2.72, w: sw - 0.2, h: 1.2, fontSize: 12, color: C.text1, align: "center", objectName: "Step text " + (i + 1) });
  });
  text(s, "And the hard parts of a real call", { x: 0.6, y: 4.1, w: 8, h: 0.4, fontSize: 18, bold: true, color: C.text2, fontFace: THEME.headFontFace, objectName: "Hard cases heading" });
  const cases = [
    [fa.FaBoxOpen, "“Send 10 boxes”", "No box size in the data, so it asks how many pieces instead of guessing"],
    [fa.FaLanguage, "Switches language", "“English mein baat karo”: switches at once and keeps the order"],
    [fa.FaExclamationTriangle, "Complaint", "Logged with a reference; a person calls back within 24 hours"],
    [fa.FaClock, "“Busy, call at 5”", "Books a callback at the time the retailer asked for"],
    [fa.FaBan, "“Don't call again”", "Added to Do-Not-Call instantly; never dialled again"],
    [fa.FaUserTie, "Wants a person", "Escalates to the sales desk; also on any technical failure"],
  ];
  for (let i = 0; i < cases.length; i++) {
    const [Ic, t, b] = cases[i]; const x = 0.6 + (i % 3) * 4.07, y = 4.6 + Math.floor(i / 3) * 1.12;
    card(s, pres, C, x, y, 3.9, 0.98, "Case " + t, HEX.lt2);
    await iconCircle(s, pres, C, Ic, x + 0.15, y + 0.2, 0.55, C.accent1, t);
    text(s, t, { x: x + 0.85, y: y + 0.1, w: 2.95, h: 0.32, fontSize: 14, bold: true, color: C.text2, objectName: t + " title" });
    text(s, b, { x: x + 0.85, y: y + 0.43, w: 2.95, h: 0.52, fontSize: 12, color: C.text1, objectName: t + " text" });
  }

  // 4. technology stack
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("Technology stack: built today, and the production path", { placeholder: "title" });
  const hdr = (t) => ({ text: t, options: { bold: true, color: HEX.lt1, fill: { color: HEX.dk2 }, fontSize: 13 } });
  const rows = [
    ["Telephony", "Browser call console that behaves like a phone call", "CPaaS / SIP trunk (Exotel, Plivo, Twilio India), DLT-registered numbers"],
    ["Speech-to-text", "Google speech on the server + Chrome Web Speech, 11 locales, confidence gating", "Streaming Indic ASR (Sarvam, Google Chirp, AI4Bharat) with a brand vocabulary"],
    ["Text-to-speech", "Gemini TTS, then Microsoft neural voices, then gTTS; English brand words re-scripted", "One streamed Indic brand voice; numbers and ₹ spoken naturally"],
    ["Conversation", "Rule engine (offline, 11 languages) or LLM with function calling: Gemini, Claude, Groq", "Hybrid router: rule fast path for routine turns, LLM for open-ended ones"],
    ["Business logic", "Python: NLU, recommendation rules, order state machine, 19 tools", "Same code as a stateless service"],
    ["Data", "SQLite built from the challenge workbook", "Distributor management and SFA APIs, retailer master"],
    ["Backend & UI", "FastAPI + live call console (HTML/JS), 56 automated scenarios", "Kubernetes, Redis call state, event stream, dashboards"],
  ];
  const tbl = [[hdr("Layer"), hdr("Prototype (working today)"), hdr("Production choice")]].concat(rows.map((r, i) => r.map((c, j) => ({
    text: c, options: { fontSize: 12.5, bold: j === 0, color: j === 0 ? HEX.dk2 : HEX.dk1, fill: { color: i % 2 ? HEX.lt1 : HEX.lt2 } } }))));
  s.addTable(tbl, { x: 0.6, y: 1.4, w: 12.1, colW: [1.9, 5.1, 5.1], rowH: 0.62, valign: "middle", margin: [4, 8, 4, 8], border: { type: "solid", pt: 0.75, color: "D5E3DC" }, objectName: "Stack table" });

  // 5. integrations
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("Key integrations", { placeholder: "title" });
  for (let i = 0; i < 6; i++) {          // links first, so the hub and cards sit on top of them
    const left = i < 3, cy = 1.4 + (i % 3) * 1.85 + 0.8, hy = 4.1 + ((i % 3) - 1) * 0.75;
    link(s, pres, C, left ? 4.6 : 8.73, cy, left ? 5.5 : 7.84, hy, "Link " + (i + 1));
  }
  s.addShape(pres.shapes.OVAL, { x: 5.17, y: 2.6, w: 3.0, h: 3.0, fill: { color: C.text2 }, line: { color: C.text2 }, objectName: "Hub" });
  await iconCircle(s, pres, C, fa.FaRobot, 6.27, 2.9, 0.8, C.accent1, "Agent");
  text(s, "AI Sales Agent", { x: 5.37, y: 3.8, w: 2.6, h: 0.45, fontSize: 18, bold: true, color: C.background1, align: "center", fontFace: THEME.headFontFace, objectName: "Hub title" });
  text(s, "tools API", { x: 5.37, y: 4.25, w: 2.6, h: 0.4, fontSize: 14, color: C.accent5, align: "center", objectName: "Hub subtitle" });
  const integ = [
    [fa.FaPhoneVolume, "Telephony / CPaaS", "Dialling, consent and DND checks, call recording", "Next"],
    [fa.FaWarehouse, "Distributor management", "Live stock and billing price per distributor; retailer → distributor mapping", "Built on workbook data"],
    [fa.FaClipboardCheck, "Order management", "Order JSON with an idempotency key; prototype feed at /api/oms/orders + CSV", "Built (mock)"],
    [fa.FaAddressBook, "Retailer master & CRM", "Purchase history, preferred brands and calling window, Do-Not-Call register", "Built on workbook data"],
    [fa.FaHeadset, "Human sales desk", "Escalations, complaints (24 h), callbacks at the retailer's time", "Built (records)"],
    [fa.FaChartLine, "Analytics & WhatsApp", "Event stream to dashboards; order summary on WhatsApp after the call", "Next"],
  ];
  for (let i = 0; i < integ.length; i++) {
    const [Ic, t, b, tag] = integ[i]; const left = i < 3; const x = left ? 0.6 : 8.73, y = 1.4 + (i % 3) * 1.85, w = 4.0;
    card(s, pres, C, x, y, w, 1.6, "Integration " + t, HEX.lt2);
    await iconCircle(s, pres, C, Ic, x + 0.18, y + 0.2, 0.6, C.accent1, t);
    text(s, t, { x: x + 0.95, y: y + 0.15, w: 2.95, h: 0.35, fontSize: 15, bold: true, color: C.text2, objectName: t + " title" });
    text(s, b, { x: x + 0.95, y: y + 0.52, w: 2.95, h: 0.7, fontSize: 12, color: C.text1, objectName: t + " text" });
    const built = tag.startsWith("Built");
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: x + 0.95, y: y + 1.22, w: 1.9, h: 0.26, rectRadius: 0.13, fill: { color: built ? "D6F0E3" : "FFF1D6" }, line: { color: built ? "D6F0E3" : "FFF1D6" }, objectName: t + " status" });
    text(s, tag, { x: x + 0.95, y: y + 1.22, w: 1.9, h: 0.26, fontSize: 10.5, bold: true, color: built ? C.accent1 : "9A4D00", align: "center", valign: "middle", objectName: t + " status text" });
  }
  await pres.writeFile({ fileName: path.join(OUT, "Marico_AI_Sales_Agent_Solution.pptx") });
  await applyTheme(path.join(OUT, "Marico_AI_Sales_Agent_Solution.pptx"), THEME);
}

// ================================================================ SCALABILITY APPROACH (3 slides)
async function scaleDeck() {
  const { pres, C } = newDeck("Marico AI Sales Agent: Scalability Approach");
  pres.addSection({ title: "Scalability" });

  await cover(pres, C, "Scalability", "Scalability Approach", "From a pilot to 5 lakh retailers across geographies and languages");
  // 1. sizing
  let s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Scalability" });
  s.addText("Scaling to 5 lakh retailers: what it takes", { placeholder: "title" });
  text(s, "Sized for the worst case: every one of 5 lakh retailers called on the same day", { x: 0.6, y: 1.2, w: 12, h: 0.4, fontSize: 15, italic: true, color: C.accent4, objectName: "Sizing note" });
  const big = [
    ["~4,550", "peak concurrent calls", "40% of retailers want 17:00–19:00; includes retries"],
    ["~9 lakh", "voice minutes a day", "about 1.8 minutes per call"],
    ["~111/s", "peak LLM requests", "70% of turns on the rule fast path (~370/s without)"],
    ["₹26", "cost per order", "vs ₹54 with human telecallers (~6,250 people)"],
  ];
  big.forEach(([v, l, n], i) => {
    const x = 0.6 + (i % 2) * 3.4, y = 1.8 + Math.floor(i / 2) * 2.45;
    card(s, pres, C, x, y, 3.2, 2.25, "Sizing card " + (i + 1), i === 3 ? "DFF1E8" : HEX.lt2);
    text(s, v, { x: x + 0.25, y: y + 0.2, w: 2.8, h: 0.85, fontSize: 40, bold: true, color: i === 3 ? C.accent1 : C.text2, fontFace: THEME.headFontFace, objectName: "Sizing value " + (i + 1) });
    text(s, l, { x: x + 0.25, y: y + 1.05, w: 2.8, h: 0.4, fontSize: 16, bold: true, color: C.text1, objectName: "Sizing label " + (i + 1) });
    text(s, n, { x: x + 0.25, y: y + 1.45, w: 2.8, h: 0.7, fontSize: 12, color: C.accent4, objectName: "Sizing note " + (i + 1) });
  });
  s.addChart(pres.charts.BAR, [{ name: "Share of retailers", labels: ["10–12", "12–14", "15–17", "17–19"], values: [12, 29, 19, 40] }], {
    x: 7.6, y: 1.8, w: 5.1, h: 4.7, barDir: "col", objectName: "Calling window chart",
    showTitle: true, title: "Preferred calling window (% of retailers)", titleFontSize: 14, titleColor: HEX.dk2, titleFontFace: "+mn-lt",
    chartColors: [HEX.accent1], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0\"%\"", dataLabelFontSize: 13, dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt",
    catAxisLabelColor: HEX.accent4, catAxisLabelFontSize: 12, catAxisLabelFontFace: "+mn-lt", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    showLegend: false, barGapWidthPct: 60,
  });
  text(s, "Spread the evening peak: pace calls through the window and offer other slots. Assumptions are editable in scripts/impact_model.py.", { x: 7.6, y: 6.5, w: 5.1, h: 0.45, fontSize: 11, color: C.accent4, objectName: "Chart note" });

  // 2. architecture at scale
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Scalability" });
  s.addText("Architecture at scale: plan, queue, dial, talk, book", { placeholder: "title" });
  const stages = [
    [fa.FaCalendarCheck, "Planner", "Nightly call list: due × value × window; skips DNC"],
    [fa.FaStream, "Call queue", "Per calling window and region"],
    [fa.FaPhoneAlt, "Dialer", "Pacing, retries, consent and DND checks"],
    [fa.FaMicrophone, "Voice pods", "ASR, TTS, turn detection; autoscaled per region"],
    [fa.FaComments, "Conversation", "Rule fast path → LLM; stateless"],
    [fa.FaShieldAlt, "Tools API", "Stock, price, orders; atomic reservation"],
  ];
  const w2 = 1.75, g2 = 0.32;
  for (let i = 0; i < stages.length; i++) {
    const [Ic, t, b] = stages[i]; const x = 0.6 + i * (w2 + g2);
    card(s, pres, C, x, 1.4, w2, 2.2, "Stage " + t, HEX.lt2);
    await iconCircle(s, pres, C, Ic, x + 0.15, 1.55, 0.52, C.accent1, t);
    text(s, t, { x: x + 0.15, y: 2.15, w: w2 - 0.3, h: 0.35, fontSize: 15, bold: true, color: C.text2, objectName: t + " title" });
    text(s, b, { x: x + 0.15, y: 2.5, w: w2 - 0.3, h: 1.05, fontSize: 12, color: C.text1, objectName: t + " text" });
    if (i < stages.length - 1) arrow(s, pres, C, x + w2 + 0.03, 2.5, x + w2 + g2 - 0.03, 2.5, "Stage arrow " + (i + 1));
  }
  card(s, pres, C, 0.6, 3.8, 12.1, 0.5, "Event stream band", "DFF1E8");
  text(s, [
    { text: "Event stream  ", options: { bold: true, color: HEX.dk2 } },
    { text: "→ distributor order systems  → dashboards (conversion, order value, escalations)  → human sales desk", options: { color: HEX.dk1 } },
  ], { x: 0.85, y: 3.8, w: 11.7, h: 0.5, fontSize: 13.5, valign: "middle", objectName: "Event stream text" });
  const choices = [
    [fa.FaBolt, "Hybrid conversation", "Routine turns (“haan”, “15 bhej do”) go to the rule engine in milliseconds at near-zero cost; the LLM takes only open-ended turns. Both already share one tools layer."],
    [fa.FaServer, "Stateless workers", "Order and pending question live in Redis by call ID, so any pod serves any turn and a crashed pod never loses an order."],
    [fa.FaLock, "No overselling", "Stock is reserved atomically per distributor and SKU at confirmation, so thousands of parallel calls can't sell the same units."],
    [fa.FaTachometerAlt, "Cost and latency", "Prompt caching, regional pods near carrier points of presence, autoscaling on concurrent calls; turn target p95 < 1.8 s."],
  ];
  for (let i = 0; i < choices.length; i++) {
    const [Ic, t, b] = choices[i]; const x = 0.6 + (i % 2) * 6.15, y = 4.55 + Math.floor(i / 2) * 1.2;
    await iconCircle(s, pres, C, Ic, x, y + 0.08, 0.55, C.accent2, t);
    text(s, t, { x: x + 0.75, y: y, w: 5.2, h: 0.35, fontSize: 15, bold: true, color: C.text2, objectName: t + " title" });
    text(s, b, { x: x + 0.75, y: y + 0.36, w: 5.2, h: 0.75, fontSize: 12.5, color: C.text1, objectName: t + " text" });
  }

  // 3. languages, geographies, rollout
  s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Scalability" });
  s.addText("Across languages and regions, rolled out in stages", { placeholder: "title" });
  card(s, pres, C, 0.6, 1.35, 5.95, 2.6, "Languages card", HEX.lt2);
  await iconCircle(s, pres, C, fa.FaLanguage, 0.8, 1.52, 0.55, C.accent1, "Languages");
  text(s, "Languages", { x: 1.5, y: 1.6, w: 4.8, h: 0.4, fontSize: 17, bold: true, color: C.text2, fontFace: THEME.headFontFace, objectName: "Languages title" });
  text(s, [
    { text: "11 working today: Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali, Odia, Assamese, English", options: { bullet: true, breakLine: true } },
    { text: "A new language is a lexicon, phrase set and voice; business rules don't change", options: { bullet: true, breakLine: true } },
    { text: "Brand and pack vocabulary for speech recognition; fine-tune on pilot audio for dialects", options: { bullet: true } },
  ], { x: 0.85, y: 2.15, w: 5.5, h: 2.1, fontSize: 13, color: C.text1, paraSpaceAfter: 5, objectName: "Languages bullets" });
  card(s, pres, C, 6.75, 1.35, 5.95, 2.6, "Regions card", HEX.lt2);
  await iconCircle(s, pres, C, fa.FaGlobeAsia, 6.95, 1.52, 0.55, C.accent1, "Regions");
  text(s, "Regions and compliance", { x: 7.65, y: 1.6, w: 4.8, h: 0.4, fontSize: 17, bold: true, color: C.text2, fontFace: THEME.headFontFace, objectName: "Regions title" });
  text(s, [
    { text: "Voice pods per language cluster (North, South, East, West), close to the carriers", options: { bullet: true, breakLine: true } },
    { text: "Each retailer's own distributor supplies stock and price, so local catalogues just work", options: { bullet: true, breakLine: true } },
    { text: "DPDP Act consent and Indian data residency; DLT registration and calling hours per region", options: { bullet: true } },
  ], { x: 7.0, y: 2.15, w: 5.5, h: 2.1, fontSize: 13, color: C.text1, paraSpaceAfter: 5, objectName: "Regions bullets" });
  const phases = [
    ["Pilot", "1 distributor · ~1,000 outlets", "Hindi + one southern language; A/B against current telecalling, 6–8 weeks"],
    ["City", "~10,000 outlets", "All distributors in one city; human desk staffed for escalations"],
    ["State", "~50,000 outlets", "All languages of the region; regional voice pod live"],
    ["National", "5 lakh outlets", "All 11 languages, every region, hybrid router at full load"],
  ];
  const pw = 2.85, pg = 0.23;
  phases.forEach(([t, sz, b], i) => {
    const x = 0.6 + i * (pw + pg), dark = i === phases.length - 1;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y: 4.2, w: pw, h: 1.75, rectRadius: 0.12, fill: { color: dark ? C.text2 : C.background2 }, line: { color: dark ? C.text2 : C.background2 }, objectName: "Phase " + t });
    text(s, `${i + 1}. ${t}`, { x: x + 0.2, y: 4.33, w: pw - 0.4, h: 0.38, fontSize: 16, bold: true, color: dark ? C.background1 : C.text2, objectName: "Phase title " + (i + 1) });
    text(s, sz, { x: x + 0.2, y: 4.71, w: pw - 0.4, h: 0.32, fontSize: 13, bold: true, color: dark ? C.accent5 : C.accent1, objectName: "Phase size " + (i + 1) });
    text(s, b, { x: x + 0.2, y: 5.05, w: pw - 0.4, h: 0.85, fontSize: 12, color: dark ? C.background1 : C.text1, objectName: "Phase text " + (i + 1) });
    if (i < phases.length - 1) arrow(s, pres, C, x + pw + 0.02, 5.07, x + pw + pg - 0.02, 5.07, "Phase arrow " + (i + 1));
  });
  text(s, [
    { text: "Gate to the next stage: ", options: { bold: true, color: HEX.dk2 } },
    { text: "order accuracy ≥ 99.5%, turn latency p95 < 1.8 s, complaint and DNC rates no worse than human-called outlets, order value per outlet up", options: { color: HEX.dk1 } },
  ], { x: 0.6, y: 6.2, w: 12.1, h: 0.45, fontSize: 12.5, objectName: "Gate text" });

  await pres.writeFile({ fileName: path.join(OUT, "Marico_AI_Sales_Agent_Scalability.pptx") });
  await applyTheme(path.join(OUT, "Marico_AI_Sales_Agent_Scalability.pptx"), THEME);
}

(async () => { await solutionDeck(); await scaleDeck(); console.log("built"); })().catch(e => { console.error(e); process.exit(1); });
