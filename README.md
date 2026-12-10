# Marico AI Telecalling Agent: Build Challenge Submission

**Author:** Giridharan P · Roll No. 2025201030 · MTech CSE, PG2

A working prototype of an AI sales agent that calls a General Trade retailer, verifies who it is
speaking to, recommends products from purchase history, checks distributor stock, understands
colloquial speech in **all 10 languages in the data** (Hindi, Tamil, Telugu, Kannada, Malayalam,
Marathi, Gujarati, Bengali, Odia, Assamese) plus English, makes one relevant cross-sell, reads the order back,
gets explicit confirmation, and writes an order record ready for the distributor's order system.
It also handles callbacks, complaints, discount requests, do-not-call requests, wrong numbers
and human escalation.

**Core idea:** the language model owns the *conversation*; plain code owns every *business rule*.
Stock caps, SKU/unit validation, pricing, "read back before confirm", no discounts and DNC are
enforced in the tool layer, so the agent cannot break them however the conversation goes.

## Quick start

```bash
pip install -r requirements.txt
python core/data.py                      # builds data/marico.db from the workbook
uvicorn server.app:app --port 8000       # open http://localhost:8000 in Chrome or Edge
```

1. Pick a retailer on the left (R064 Hindi, R010 Tamil, R014 Telugu, R005 Gujarati... R001 shows the Do-Not-Call block).
2. Press the green **call** button once. It behaves like a phone call: the agent greets you in the
   retailer's language, the mic stays open, it detects when you have finished speaking, you can
   interrupt it mid-sentence, and it hangs up by itself when the call is done. Use headphones so the
   agent does not hear its own voice.
3. Watch the order build on the right and every tool call under **Agent actions**. "Type instead" is a backup.

**Two agent modes** (switch in the header):

| Mode | Needs | Use it for |
|---|---|---|
| **Rule engine** | nothing | offline demo, regression tests, fallback. Understands and replies in all 10 data languages + English |
| **LLM agent** | one API key in a `.env` file | most natural, free-flowing conversation in the same languages |

Copy `.env.example` to `.env` and add one key. A free **Google AI Studio** key (`GEMINI_API_KEY`) runs
both the LLM agent (Gemini 3 Flash, with automatic fallback to other Gemini models when one is busy) and
the Gemini voice. Claude (`ANTHROPIC_API_KEY`), Groq and OpenAI-compatible keys also work; restart the
server and the header shows which provider is in use.

**Voice (natural, not robotic):** with `GEMINI_API_KEY` in `.env`, the agent speaks with Gemini's voice
(`gemini-3.8-flash-tts`, voice "Sulafat", warm; change with `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE`,
or set `TTS_ENGINE=edge` to turn it off). It reads all 11 languages, including the English words mixed
into them. It takes about 6 s per sentence (all sentences are requested at once). If Gemini rejects the
key, the agent uses the free voices below until the server restarts; if it is busy or over quota, it
uses them for a minute. Without the key, the agent speaks with Microsoft's neural Indian voices (Swara for
Hindi, Pallavi for Tamil, Shruti for Telugu, Sapna for Kannada, Sobhana for Malayalam, Aarohi for Marathi,
Dhwani for Gujarati, Tanishaa for Bengali, Subhasini for Odia, Yashica for Assamese, Neerja for English)
through the free `edge-tts` package. If that service is unreachable, the server uses Google's voices
(`gTTS`) instead, which cover every language (Odia is read by the Hindi voice, Assamese by the Bengali
voice). The browser's own voice is only the last resort. Both need internet but no key.

**Listening:** two engines, chosen automatically (override with "Listening" under the call bar):
- **Server listening** (any browser, the default outside Chrome): the page detects when you start and
  stop speaking, sends that clip to the local server, and the server transcribes it with Google's free
  speech service (`SpeechRecognition` package) in the call's language.
- **Browser listening** (Chrome): Chrome's built-in recognition, which shows words as you speak. If it
  errors or does not pick up your voice, the console switches to server listening by itself.

**Audio check:** the panel under the call bar shows which voices and listening engines work on your
machine, with the reason when one does not (not installed, or no internet).

**How the offline engine understands 10 languages** (`core/indic.py`): every Indic script is mapped onto a
common layout and romanised, then a per-language lexicon written in the native script maps everyday words
(yes/no, "send", "busy, call at 5 in the evening", "don't call again", "came short", numbers, units, brand
names) onto the same canonical tokens the order logic already understands. Agent replies come from
`agent/phrases.py`, which has every line in all 11 languages (checked by a test).

## Tests

```bash
python -m tests.run_scenarios        # 56 scenarios, incl. 20 regional-language calls and new-outlet flows
python tests/test_core.py            # unit tests, incl. the LLM tool loop with a fake model
python -m tests.run_scenarios --mode llm   # same suite against the LLM agent (needs a key)
```

Current result: **56/56 pass** in rule mode, including a full order and an exception (busy, complaint,
do-not-call, human request, "10 litre" ambiguity, English switch) in every language, with a check that
every agent reply is in that language's script. Transcripts are in `docs/test_results.md`.

## What's where

```
core/data.py        workbook -> SQLite; lookups; stock reservation
core/nlu.py         SKU/pack/quantity understanding (Hinglish, English, Devanagari, "darjan", boxes, litres)
core/indic.py       9 Indic scripts -> common form + per-language lexicons (Tamil ... Assamese)
core/rules.py       who/when to call, what & how much to recommend, cross-sell, alternatives, escalation
core/order.py       order state machine (draft -> read_back -> confirmed), validation, OMS record
core/records.py     orders (JSON + CSV feed), callbacks, complaints, escalations, DNC, insights, call log
agent/tools.py      the only actions the agents can take (shared by both modes)
agent/rule_agent.py deterministic dialogue manager (follows the retailer's language turn by turn)
agent/phrases.py    every agent line in 11 languages + grammar (units, dates, "and"/"or")
agent/llm_agent.py  LLM agent with function calling (Anthropic / OpenAI-compatible)
server/app.py       FastAPI: call API, neural voice endpoint, mock OMS feed, stats, reset
server/tts.py       neural voices per language (edge-tts) with fallbacks
ui/index.html       live call console: continuous listening, end-of-turn detection, barge-in, echo filter
tests/              scenario suite + unit tests
scripts/impact_model.py   business case + 5-lakh-calls/day sizing
docs/               architecture, business logic, impact, roadmap, data issues, demo script, test results
outputs/            generated records (orders/ has one JSON per order; orders_oms_feed.csv)
```

## Submission

| Item | File |
|---|---|
| Solution presentation (cover + 5 slides: architecture, stack, integrations) | `submission/Marico_AI_Sales_Agent_Solution.pdf` (+ `.pptx`) |
| Scalability approach (cover + 3 slides: pilot to 5 lakh retailers) | `submission/Marico_AI_Sales_Agent_Scalability.pdf` (+ `.pptx`) |
| Working prototype and source code | this repository |

## Deliverables map

| Brief | Where |
|---|---|
| A. Working prototype | `uvicorn server.app:app`, tests in `tests/` |
| B. Product & technology architecture + 5 lakh/day roadmap | `docs/architecture.md` |
| C. Business logic | `docs/business_logic.md` (code: `core/rules.py`) |
| D. Business impact | `docs/impact.md` (model: `scripts/impact_model.py`) |
| E. Future roadmap | `docs/roadmap.md` |
| How each requirement is handled | `docs/requirements_coverage.md` |
| Data issues found | `docs/data_issues.md` |
| Demo plan | `docs/demo_script.md` |

All data is the synthetic workbook supplied with the challenge. No real calls are placed.
