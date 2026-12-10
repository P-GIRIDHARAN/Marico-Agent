# How each requirement in the problem statement is handled

This document walks through the Marico build challenge brief, section by section, and says for each
requirement **what the agent does**, **where in the code it happens**, **how to see it in the console**
and **which automated test proves it**.

Test IDs refer to `tests/scenarios.yaml` (run `python -m tests.run_scenarios`). `CS01`–`CS19` are the 19
workbook scenarios, `S1`–`S6` the six surprise scenarios from Part E, `X1`–`X6` extra checks and `L-…`
the regional-language calls. Current result: 52/52 pass in rule mode.

## Design principle in one line

The conversation is handled by an agent (the offline **rule engine** or an **LLM**), but **every business
action goes through one tool layer** (`agent/tools.py`) that enforces the rules in code: stock caps, valid
SKUs and units, billing-price maths, read-back before confirmation, no discounts and Do-Not-Call. Neither
agent can break those rules, however the conversation goes. The console's **Agent actions** tab shows every
tool call, including the ones the rules blocked.

---

## 1. The twelve things the agent must be able to do (Part B)

| # | Requirement | How it is handled | Code | Test |
|---|---|---|---|---|
| 1 | **Initiate an outbound conversation** | Pressing *Call* creates a call session and the agent speaks first: greeting, its name, that it is Marico's AI assistant, and the shop it is calling. Before dialling, the retailer is checked against the Do-Not-Call flag and live DNC requests; blocked retailers are never dialled. Calls are simulated in the browser; no real phone numbers are used. | `server/app.py` (`POST /api/calls`), `agent/rule_agent.py` `opening()`, `core/rules.py` `call_plan()` | X1, every CS test |
| 2 | **Identify the retailer and establish context** | The retailer is identified from `Retailer_ID` / `Synthetic_Contact_ID` (names are not unique in the data). The agent confirms it is speaking to the right shop **before** discussing any purchase history. "Wrong number" ends the call without disclosing anything and logs a master-data check. | `core/data.py` `identify()`, `rule_agent._verify()`, `tools.verify_identity()` | CS15, `test_llm_brief_gated_by_identity` |
| 3 | **Communicate in the retailer's preferred language** | The opening uses `Preferred_Language` (preferences sheet wins over the master sheet). All 10 languages in the data plus English are supported in both modes. The agent follows the retailer's language turn by turn, and the microphone and voice switch with it. | `core/indic.py` (understanding), `agent/phrases.py` (every line in 11 languages), `rule_agent._language()` | L-TA1 … L-AS2, X3, L-HI1, `test_every_line_in_every_language` |
| 4 | **Understand current stock and replenishment needs** | The agent opens with what is *due*: SKUs whose days since last order have reached 80% of the shop's purchase cycle. If the retailer leads with their own need ("Parachute ka stock kam hai"), the agent follows that instead of its script. | `core/rules.py` (due-ness), `rule_agent._p_open()`, `_focus_pitch()` | CS01, X2 |
| 5 | **Recommend products from purchase history** | It pitches the top two due, in-stock SKUs, scored by value × urgency (× 1.15 for preferred brands), quoting the last order ("last time you took 9 and 6, shall I send the same again?"). A due regular that is out of stock gets one volume-matched substitute; a shop with no history is introduced to brands first, then the best-selling products in the brand it picks (business logic §3a). | `core/rules.py` `recommendations()`, `unavailable_regulars()`, `brand_suggestions()` | CS01, CS14, F1–F4 |
| 6 | **Answer questions about products, prices and pack sizes** | Prices (billing and MRP), available pack sizes and stock come straight from the catalogue and inventory, never invented. | `rule_agent._question()`, `tools.get_product_info()` / `search_products()` | X4 |
| 7 | **Understand quantities, including colloquial ones** | Numbers in words and digits in every language, "darjan / aadha darjan", "same as last time", "a few more" (asks for a number), volumes such as "10 litre" (asks: 1 L × 10 or 5 L × 2), and boxes (asks for pieces, or uses the retailer's own "ek box mein 12"). | `core/nlu.py`, `core/indic.py`, `rule_agent._p_clarify_*()` | CS07, CS11, CS12, S5, X2, L-GU2 |
| 8 | **Cross-sell and upsell** | One cross-sell per call, only from the mapped `Cross_Sell_Opportunity`, only after the main order, only if in stock, never after a complaint or a "not interested". Each pitch carries a fact (their own history, margin per piece, or cost per ml). A "no" is accepted and never repeated. | `core/rules.py` `cross_sell()`, `rule_agent._ask_cross_sell()` | CS14, CS14b |
| 9 | **Capture and summarise the order** | The order is held in a state machine (`draft → read_back → confirmed`) with a change log of every edit. The console's Order tab and the order strip above the chat update live. | `core/order.py` | CS04, S4 |
| 10 | **Explicit confirmation before finalising** | The full order (every line and the total) is read back, and only an explicit "yes" confirms it. Any change after the read-back forces a new read-back. `confirm()` refuses to run unless the current order was read back. | `core/order.py` `read_back()` / `confirm()`, `tools.confirm_order()` | CS17, `test_order_rules`, `test_llm_tool_loop_enforces_rules` |
| 11 | **Structured order record for the distributor's system** | On confirmation, stock is re-validated and reserved, and an order record (order ID, retailer, distributor, SKUs, units, billing price, line and order value, confirmation status and the exact confirming words) is written as JSON per order plus a flat CSV feed. A mock OMS endpoint serves it. | `core/order.py`, `core/records.py`, `GET /api/oms/orders`, `outputs/orders/*.json`, `outputs/orders_oms_feed.csv` | every "order: confirmed" test; sample in `docs/sample_order_record.json` |
| 12 | **Recognise its limits and escalate** | Requests for a person, complaints, discount requests, two failed attempts to understand, and low-confidence speech each lead to a defined action: escalation record, callback in the shop's window, or a polite request to repeat. | `rule_agent.handle()` (global intents), `tools.escalate_to_human()` | CS06, CS08, CS10, CS18, X6 |

---

## 2. Functional requirements table (Part B, section 4)

| Capability | Expected functionality | How it is handled | Where to see it |
|---|---|---|---|
| Voice interaction | Two-way conversational voice | Hands-free call: the microphone stays open, end of turn is detected from a short pause, you can interrupt the agent (barge-in), and an echo filter stops it hearing itself. Speech recognition: Chrome's built-in recognition, or the server's (Google free speech service) in any browser, with automatic switch-over. Voice: Microsoft neural Indian voices (`edge-tts`), then Google voices (`gTTS`), then the browser's voice. Mixed lines are spoken in full, including English brand names. | Call button; ⚙ settings shows the audio check. Code: `ui/index.html`, `server/tts.py`, `server/stt.py` |
| Retailer identification | Identify from supplied data | See requirement 2 above. | Left panel and call header |
| Language adaptation | Speak the preferred language | See requirement 3 above. | "Speaking …" chip next to the timer |
| Personalisation | Use purchase history | Greeting uses the shop's form of address; the pitch quotes their last quantities; suggested quantity = 0.7 × cycle demand + 0.3 × last order, capped by stock; preferred brands get a boost. | **Call brief** tab: every recommendation shows its reason |
| Product discovery | Access the catalogue | All 20 SKUs with brand, pack size, MRP and billing price; fuzzy matching of colloquial names in Latin and native scripts. | **Call brief → Distributor stock** table |
| Recommendations | Based on buying patterns | Due-ness × value × preferred-brand scoring (business logic §2). | **Call brief** tab (marked "will pitch") |
| Inventory awareness | Check distributor stock before suggesting | Stock is read from the retailer's **mapped** distributor. Out-of-stock SKUs are never pitched; if asked for, the agent says so, offers one in-stock alternative and logs the unmet demand. Quantities above stock are refused, and the available amount is offered. Stock is reserved on confirmation, so later calls see the new level. | Out-of-stock warning in **Call brief**; red dots in the stock table. Tests CS03, CS13, S2 |
| Order capture | Products, pack sizes, quantities | NLU turns each utterance into SKU + quantity + unit; ambiguous items lead to a clarifying question instead of a guess. | **Order** tab |
| Order validation | Validate quantities and SKUs | `Order._validate()` rejects unknown SKUs, non-whole quantities, amounts below the minimum and amounts above stock. `set_item_quantity` rejects units without a defined conversion ("box"). | Blocked actions show ⚠ in **Agent actions** |
| Order confirmation | Read back and obtain confirmation | See requirement 10 above. | Order tab progress bar: Verified → Taking order → Read back → Confirmed |
| Structured output | Order record in a structured format | See requirement 11 above. | **Order** tab → "View the order record (JSON)"; **Records** tab |
| Exception handling | Objections, callbacks, complaints, escalation | See section 4 below. | **Order** tab → "Also recorded in this call" |

---

## 3. The six surprise scenarios (Part E)

Each one can be triggered live from the console with the **Test lines** buttons under the text box, by
voice, or by typing.

| Surprise scenario | What the agent does | Test |
|---|---|---|
| Retailer switches from Hindi to English | Detects the switch from the words used (or an explicit request), replies in English from then on, and moves the microphone and voice to English. The order in progress is kept. | S1, CS05, L-TA3 |
| Asks for an out-of-stock product | Checks the mapped distributor's stock, says it is not available, offers one in-stock alternative from the same family, and logs the unmet demand as a market insight. The out-of-stock SKU can never enter the order. | S2, CS03 |
| Complains about an incorrect previous order | Apologises, logs a complaint with a reference number, raises a high-priority escalation (24-hour follow-up), then asks whether to still take today's order. No cross-sell after a complaint. | S3, CS06, L-KN2 |
| Changes a quantity midway | "10 nahi 15 kar do" updates the line (logged in the change log). A change after the read-back forces a fresh read-back. | S4, CS04, CS17 |
| Asks for 10 boxes instead of 10 pieces | The data has no case size, so the agent never guesses: it asks how many pieces, or uses the retailer's own definition ("ek box mein 3") and reads the converted quantity back. | S5, CS07 |
| Refuses an order but agrees to a callback | Accepts the "no" without pushing, offers a callback, and turns "kal shaam" into a concrete date and time (17:00 the next day) in a callback record. | S6, CS02, CS09 |

---

## 4. Exception handling in detail

| Situation | Behaviour | Record written | Test |
|---|---|---|---|
| Busy, "call me after 5" | Confirms the time back and ends politely | `callbacks` (date + hour) | CS02, L-TA2 |
| Not interested | Accepts; logs any demand signal (e.g. competitor promotion) | `insights` | CS09, CS19 |
| Discount request | Never promises one; billing price stands; a rep is informed | `escalations` (low priority) | CS08 |
| Wants a human | Escalates and promises a call within the shop's window | `escalations` | CS10, L-MR2 |
| Complaint about a past order | Apology, reference number, 24-hour follow-up | `complaints` + `escalations` (high) | CS06, S3 |
| "Don't call again" | Confirms and ends; the retailer is blocked from future calls | `dnc_requests` | CS16, L-TE2, L-OR2 |
| Wrong person / wrong number | Discloses nothing and ends | `calls` outcome `wrong_party` | CS15 |
| Unclear speech (low recognition confidence) | Asks the retailer to repeat instead of acting on a guess | none | CS18 |
| Two unclear replies in a row | Apologises and hands over to a human callback | `escalations` | X6 |
| Asks "are you a robot?" | Says it is an AI assistant and offers a human | none | covered in phrases |

---

## 5. Data-use principles (Part C)

| Principle in the brief | How it is applied |
|---|---|
| All data is synthetic | The workbook is loaded as-is into SQLite (`core/data.py`); no real numbers are dialled. |
| Use the retailer-to-distributor mapping for stock | Every stock check uses `Retailer_Master.Distributor_ID` (`DataStore.stock()`). |
| Never accept more than `Available_Stock_Units` | Enforced in `Order._validate()`, so it applies to both agent modes; stock is re-checked again at confirmation. |
| Use `Distributor_Billing_Price_INR` for order value | Line value = billing price × units; MRP is shown only as reference (and for margin in cross-sell pitches). `discount_inr` is always 0. |

Thirteen data-quality issues found in the workbook (including that the brief's sample call targets a
Do-Not-Call retailer) are documented in `docs/data_issues.md` with how each is handled.

---

## 6. The deliverables (Part B, section 5)

| Deliverable | Where |
|---|---|
| A. Working prototype | `uvicorn server.app:app --port 8000`, then open http://localhost:8000. Two modes: Rule engine (offline) and LLM agent. |
| B. Product and technology architecture, and scaling to 5 lakh outlets a day | `docs/architecture.md` |
| C. Business logic (when to call, what and how much to recommend, when to cross-sell and escalate) | `docs/business_logic.md`, implemented in `core/rules.py` |
| D. Business impact assessment | `docs/impact.md`, model in `scripts/impact_model.py` |
| E. Future roadmap | `docs/roadmap.md` |

---

## 7. Evaluation criteria (Part E, section 7) and where they are addressed

| Criterion (weight) | What to show |
|---|---|
| Working prototype and completeness (25%) | A full call end to end, ending in the order record JSON; 52/52 automated scenarios |
| Conversation quality and naturalness (20%) | Native-language greeting, follows the retailer's lead, interruptible, short replies |
| Business logic and personalisation (20%) | The **Call brief** tab: every recommendation and quantity shows its reason |
| Technical architecture and integration (15%) | The tool layer, mock OMS feed (`/api/oms/orders`), `docs/architecture.md` |
| Exception handling and reliability (10%) | The **Test lines** buttons for each surprise scenario; blocked actions in **Agent actions** |
| Commercial thinking and scalability (10%) | `docs/impact.md` (cost per order, AOV, conversion) and the 5-lakh-calls-a-day sizing |

---

## 8. The console (how a user moves through a call)

1. **Choose a retailer** (left). *Today's call list* is ranked by priority; search by name, ID or city, and filter by language. Do-Not-Call retailers are marked.
2. **Read the call brief** (right): why to call today, products to recommend with reasons, the cross-sell, and the distributor's stock.
   The left sidebar, under the retailer list, shows **live distributor stock for the items this retailer regularly buys** (refreshed after every turn, with the quantity already in the order) and **suggested products** below it: same-again items, substitutes for out-of-stock regulars, brand starters for a new outlet, and the cross-sell. During a call the retailer list shrinks so this stays visible.
3. **Call** (centre): press the green button and talk, or type. **Test lines** send ready-made retailer replies for each tricky scenario.
4. **Watch the outcome**: the order strip and the Order tab fill in live; a green banner shows the order ID once it is placed. Callbacks, complaints and escalations appear as cards.
5. **Review**: *Agent actions* (every tool call, with blocked ones marked), *Records* (all calls so far) and *Stats* (conversion, average order value, outcomes).

Settings (⚙) hold the microphone language, recognition engine, interruption toggle, the unclear-speech
test and the audio check. *Reset demo* restores stock and clears records. The help (?) explains the
flow. Shortcuts: `/` to type, `Esc` to stop the agent speaking, `Ctrl+Enter` to start or end a call.

---

## 9. Known limitations

Stated plainly, so a reviewer is not surprised:

- **A complaint during the read-back can be misread as a quantity change.** If the agent has already read the order back and the retailer complains with numbers ("12 ki jagah 8 piece aaye"), the quantity on the order is changed to 8 instead of a complaint being logged. The same complaint earlier in the call is handled correctly (S3, CS06). Cause: the complaint check in `rule_agent.handle()` is skipped while a confirmation is pending unless the word "complaint" or "shikayat" is used.
- **Naming a different product while answering a clarifying question.** After "how many pieces in a box of Parachute 1 litre?", the reply "Parachute 200 ml ke 12 piece" is applied to Parachute 1 litre. Asked normally, the same request is handled correctly (S2).
- **"No, that's all" at the read-back** is taken as "I want to change something", so the agent asks what to change before reading the order back again.
- **Voice quality** depends on free, internet-based voices (Microsoft neural, then Google). They are clear but less natural than paid voices.
- **Calls are simulated** in the browser. Real outbound calling needs a telephony provider and a consent-based setup (see `docs/roadmap.md`).
