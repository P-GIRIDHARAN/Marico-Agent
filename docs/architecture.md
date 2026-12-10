# B. Product and technology architecture

## Design principle

**The language model owns the conversation; code owns the business rules.**
A sales call has two very different kinds of work:

- *Understanding and talking*: language switching, colloquial phrasing, tone, objections. This is where LLMs shine.
- *Deciding and committing*: is it in stock, what does it cost, is the unit clear, has the retailer heard the full order and said yes. Here a mistake costs money and trust, so it must be deterministic.

So the agent never "decides" an order in free text. It can only act through a small set of tools
(`agent/tools.py`). Each tool validates and refuses bad actions with a reason the agent then explains
to the retailer. The unit test `test_llm_tool_loop_enforces_rules` shows a model trying to exceed
stock, order in boxes and confirm without a read-back. All three are refused.

## Prototype stack

```mermaid
flowchart LR
  subgraph Browser["Voice console (Chrome/Edge)"]
    MIC[Mic] --> STT[Web Speech API<br/>speech-to-text]
    TTS[speechSynthesis<br/>text-to-speech] --> SPK[Speaker]
  end
  STT -- text + confidence --> API[FastAPI<br/>server/app.py]
  API --> AG{Agent}
  AG -->|rule mode| RE[Rule dialogue manager<br/>agent/rule_agent.py]
  AG -->|LLM mode| LLM[LLM + function calling<br/>agent/llm_agent.py]
  RE --> T[Tools layer<br/>agent/tools.py]
  LLM --> T
  T --> NLU[SKU / quantity / unit<br/>core/nlu.py]
  T --> R[Business rules<br/>core/rules.py]
  T --> O[Order state machine<br/>core/order.py]
  R --> DB[(SQLite from workbook<br/>core/data.py)]
  O --> DB
  O --> OMS[[Order record JSON + CSV feed<br/>/api/oms/orders]]
  T --> REC[[Callbacks · complaints · escalations<br/>DNC · market insights]]
  API -- reply text --> TTS
```

| Layer | Prototype | Production choice |
|---|---|---|
| Telephony | Browser (simulated call) | SIP trunk / CPaaS (e.g. Exotel, Plivo, Twilio India) with consented numbers, DLT-registered headers |
| Voice orchestration | Browser loop (speak → listen) | Streaming framework (Pipecat or LiveKit Agents): barge-in, voice activity detection, sub-second turn-taking |
| Speech-to-text | Web Speech API in the call's language (11 locales), continuous, with end-of-turn detection, barge-in and an echo filter | Indic streaming ASR (e.g. Sarvam, Google Chirp, AI4Bharat models) with a custom vocabulary of brand and pack names |
| Text-to-speech | Microsoft neural Indian voices via `edge-tts` (one per language), sentence-streamed; browser voice fallback | Indic neural TTS with a consistent brand voice; numbers and ₹ spoken naturally |
| Conversation | Rule engine **or** LLM with tools | Hybrid: rule fast path for routine turns, LLM for open-ended ones (below) |
| Recommendation | `core/rules.py` (transparent heuristics) | Same rules + learned propensity models once outcome data exists |
| Data | SQLite built from the workbook | Distributor management system / SFA APIs, live inventory, retailer master |
| Order integration | JSON per order + CSV feed + `/api/oms/orders` | Push to the distributor's order system (API or SFTP) with idempotency keys and acknowledgements |

## Conversation logic

- **Identity first.** Nothing about the retailer's business is said until the person confirms who they are.
  In LLM mode the purchase-history tool refuses to answer before `verify_identity(true)`.
- **One pending question at a time**, plus a queue of clarifications. If the retailer says three things at
  once (e.g. "500 ml ke 15 aur 200 ml ke 10, aur Saffola 10 litre"), clear items go into the order and
  unclear ones are asked about one by one.
- **Language follows the retailer.** It is detected on every turn from the script and words used, or an
  explicit request ("English mein baat karo", "இங்கிலீஷ்ல பேசலாமா"), and switches immediately in both modes
  for all 10 data languages + English, without losing order state. The mic and voice follow it.
- **Offline multilingual understanding** (`core/indic.py`): the 9 Indic scripts share one Unicode layout, so
  they are mapped to a common form and romanised; per-language lexicons (written in native script) map
  everyday phrases and numbers onto canonical tokens; stems match word prefixes to cope with
  agglutinative suffixes in Tamil, Telugu, Kannada and Malayalam.
- **Order state machine**: `draft → read_back → confirmed`. Any change after a read-back returns the order to
  draft, which forces a full re-read before confirmation (scenario CS17).
- **Low-confidence speech** (ASR confidence < 0.6) touching a product or quantity is never acted on; the agent asks again (CS18).

## Recommendation engine

Transparent rules (details in `business_logic.md`): due items come from the retailer's cycle and days since
last order. Quantity = cycle demand blended with the last order, capped at stock. One cross-sell comes
from the mapped opportunity and must be in stock and not already ordered. Every suggestion carries a
human-readable reason, shown in the console.

## Data integration

- The retailer→distributor mapping decides which stock is checked (data-use principle 2).
- Stock is reserved when an order is confirmed, so the next call sees the reduced level.
- Order value uses `Distributor_Billing_Price_INR`; MRP is only spoken as reference (principle 4).
- Every order record carries: order ID, call ID, retailer, distributor, SKU lines (qty, unit price,
  line value), total, `discount_inr: 0`, `confirmation_status`, the retailer's confirmation words, and a
  change log of every edit in the call.

## Scaling to 5 lakh outlets called per day

Sizing from `scripts/impact_model.py` (assumptions editable):

| | Estimate |
|---|---|
| Busiest window (17:00–19:00) | 40% of retailers prefer it → ~2 lakh calls in 2 hours |
| Peak concurrent calls | ~4,500 (incl. 30% retry overhead) |
| Voice minutes per day | ~9 lakh |
| Peak LLM requests/sec | ~110, if ~70% of turns go through the rule fast path; ~370 without |

**Architecture at scale**

```mermaid
flowchart LR
  P[Planner<br/>nightly call list:<br/>due score × value × window] --> Q[(Call queue<br/>per window, per region)]
  Q --> D[Dialer workers<br/>pacing, retries, DND/consent checks]
  D --> V[Voice pods<br/>ASR · TTS · VAD<br/>autoscaled by concurrency]
  V --> C[Conversation service<br/>rule fast path → LLM fallback]
  C --> TL[Tools API<br/>stock · pricing · orders]
  TL --> DMS[(Distributor systems<br/>inventory + orders)]
  C --> EV[(Event stream)]
  EV --> W[Warehouse / dashboards<br/>conversion, AOV, escalations]
  EV --> H[Human desk<br/>callbacks, complaints]
```

1. **Plan, don't just dial.** A nightly job scores every outlet (due-ness × expected value), skips DNC and
   recently-ordered outlets, and spreads calls across each outlet's preferred window. The prototype's
   `rules.call_list()` is this planner in miniature.
2. **Spread the peak.** With 40% of retailers preferring 17:00–19:00, the dialer should pace calls through the
   window and offer alternative windows to flatten the peak. That reduces telephony and compute capacity.
3. **Hybrid conversation for cost and latency.** Most turns are routine ("haan", "15 bhej do", "nahi"). The
   deterministic engine handles them in milliseconds at near-zero cost, and the LLM is used only for
   open-ended turns. This prototype already has both engines behind the same tools.
4. **Regional voice pods.** Deploy ASR/TTS per language cluster (Hindi belt, South, East, West) close to the
   telecom carrier's points of presence; autoscale on concurrent calls; prompt caching for the LLM.
5. **Stateless conversation workers.** Call state (order, pending question) lives in Redis keyed by call ID, so any
   worker can serve any turn and a crashed pod doesn't drop the order.
6. **Inventory consistency.** Reserve stock atomically per distributor-SKU (row lock or Redis counter) at
   confirmation time to prevent overselling when thousands of calls hit one distributor.
7. **Rollout.** 1 distributor → 1 city → 1 state, comparing against human-called control outlets.

## Reliability and safety

- Tool errors are explained to the retailer, never hidden. An LLM/API failure triggers a polite handover and a
  high-priority callback instead of a broken call (`llm_agent._turn`).
- The agent says it is an AI at the start and whenever asked, and offers a human callback.
- DNC is checked before dialling and recorded instantly when a retailer asks (CS16).
- Wrong-party calls disclose nothing (CS15) and raise a master-data check.
