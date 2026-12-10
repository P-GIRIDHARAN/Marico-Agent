# Demo script (about 10 minutes)

**Before you start:** `uvicorn server.app:app --port 8000`, open Chrome or Edge at `localhost:8000`, press
**Reset demo**, allow microphone access, use a headset, and check the header says **Neural voice**. Press the
green call button once; from then on just talk (no buttons). Every language works in the offline engine.

## 1. Frame the problem (45 s)
"Telecallers reach about 80 shops a day, at the wrong time, with the same script. This agent calls every
due shop in its own window and language, opens with what that shop actually buys, and only commits
orders the distributor can fulfil."

## 2. Show the decision before the call (60 s): left panel
- Open the call list: 89 due shops, ranked by value × urgency, grouped by calling window.
- Select **R001 Sharma Traders**: *Do-Not-Call*. "The brief's own sample retailer is DNC, so the agent refuses to dial it."
- Select **R064 Mahalaxmi Agency**: due items with suggested quantities and the reason behind each; P002 is out of
  stock at D007 so it is never pitched; one cross-sell (Saffola Gold).

## 3. Happy path by voice (2.5 min): R064
| You say | Point out |
|---|---|
| "Haan ji, Parachute 500 ml ka stock kam hai, 12 piece bhej dijiye" | identity confirmed; item captured; agent offers the *other* due item once |
| "Nahi bas" | one cross-sell, with a factual reason |
| "Haan, bhej do" | read-back of every line plus total |
| "Haan confirm kar dijiye" | order JSON on the right, pushed to `/api/oms/orders` |

Show **Agent actions**: every step is a tool call, and the rules live there.

## 4. Let the panel pick the surprise scenarios (4 min)
| Surprise | Say this (R064 unless noted) | What it shows |
|---|---|---|
| Hindi → English | after the pitch: "Can we talk in English? Please send the same quantity." | switches language, keeps the order |
| Out-of-stock item | "Parachute 200 ml ke 12 piece bhej do" | says it's unavailable, offers one in-stock alternative, logs unmet demand |
| Complaint | "Pichhli baar Parachute 500 ml kam aaya tha" | apology, complaint + escalation with the recorded qty, then asks before continuing |
| Change midway | "...10 piece bhej do" then "acha 10 nahi 15 kar do" | updates the right line, re-reads before confirming |
| 10 boxes | "Parachute 1 litre ke 10 box bhej do" → "ek box mein 3 piece" | refuses to guess; uses the retailer's definition: 10 × 3 = 30 |
| Refuse, then callback | "abhi order nahi dena" → "haan, kal shaam ko call kar lena" | no order; callback for tomorrow 5 PM |

Extra if time allows: tick **Simulate unclear speech** and say an order (agent asks again); ask "are you a robot?";
"mujhe sales representative se baat karni hai"; "dobara call mat karna" (R064 then disappears from the call list).

## 5. Regional languages (60 s)
Call **R010 (Chennai, Tamil)**: the agent greets in Tamil and the mic listens in Tamil automatically.
Say "ஆமா சொல்லுங்க", then "பாராசூட் 500 ml பத்து பீஸ் அனுப்புங்க", decline extras with "வேண்டாம்",
confirm with "ஆமா". Then say "இங்கிலீஷ்ல பேசலாமா?" mid-call to show it switching to English.
Repeat quickly with R014 (Telugu) or R005 (Gujarati) if the panel wants another language.

## 6. Close on the numbers (60 s)
- `python -m tests.run_scenarios`: 32/32, including all 19 workbook scenarios and the 6 surprise scenarios.
- Impact (docs/impact.md): ~₹26 vs ~₹54 per order; +3.7% order value from cross-sell alone, even assuming lower conversion.
- Scale: ~4,500 concurrent calls at peak for 5 lakh calls a day; the hybrid rule + LLM design keeps it to about 110 LLM requests/sec.

**Backup:** if the mic or network fails, type the same lines; the transcripts in `docs/test_results.md` show every scenario.
