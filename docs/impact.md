# D. Business impact assessment

The agent changes five levers at once: it **reaches more outlets** (elastic capacity, right time of
day), **converts** at a comparable rate, **raises order value** (cycle-based quantities plus one targeted
cross-sell), **widens assortment** (one new or lapsed SKU offered per call), and **cuts cost per order**.
The base case below assumes the AI converts *worse* than a good human telecaller and still comes out ahead.

### Inputs taken from the synthetic data

| Input | Value |
|---|---|
| Average typical order value (Retailer_Preferences) | ₹6,336 |
| Retailers with a valid cross-sell opportunity now | 62 / 100 |
| Average value of the one cross-sell suggestion | ₹928 |
| Retailers due for a call today (rules engine) | 89 (excl. 3 DNC) |
| Preferred calling windows | 10:00-12:00: 12%, 12:00-14:00: 29%, 15:00-17:00: 19%, 17:00-19:00: 40% |

### Unit economics (base case)

| Metric | Human telecaller | AI agent | Why it moves |
|---|---|---|---|
| Calls per day | 80 per caller | elastic (thousands in parallel) | concurrency |
| Connect rate | 55% | 65% | dials inside each retailer's preferred window, auto-retries |
| Order conversion (of connects) | 50% | 45% | kept conservative: assumes AI converts slightly worse |
| Average order value | ₹6,336 | ₹6,568 | +₹232 from one accepted cross-sell in 25% of orders; suggested qty from cycle demand |
| Cost per order | ₹54 | ₹26 | ~₹7.6 per dial at ₹3.5/min blended |
| Assortment | habit-driven | +1 targeted SKU offer per call | cross-sell rules + trade-up logic |

### What 5 lakh calls a day implies

| Quantity | Estimate |
|---|---|
| Human telecallers needed for the same volume | ~6,250 |
| Busiest window share (17:00-19:00) | 40% of calls |
| Peak concurrent calls (incl. 1.3x retry overhead) | ~4,550 |
| Peak LLM requests/sec (with 70% of turns on the rule fast path) | ~111 |
| Voice minutes per day | ~9.0 lakh |
| Variable cost per day | ~₹38 lakh |
| Orders per day | ~1.46 lakh |
| Average order value uplift vs today | +3.7% (cross-sell only; quantity nudges not counted) |
| Cost per order at scale | ~₹26 vs ₹54 with people |

_All non-data rows are assumptions in `scripts/impact_model.py`; change them and re-run._


## Lever by lever

| Lever | Mechanism in the prototype | KPI to track in a pilot |
|---|---|---|
| **Retailer engagement** | Calls in each shop's preferred window; speaks their language; remembers their last order; callbacks honoured at the requested time | connect rate, callback completion, DNC opt-out rate, call satisfaction (1-question survey) |
| **Calling productivity** | Unlimited parallel calls; prioritised call list; no dead time on unanswered calls | outlets covered per day, cost per connected minute |
| **Order conversion** | Opens with a concrete, personalised suggestion ("9 last time, shall I send 8?") instead of "any order?"; handles objections and callbacks instead of losing the call | orders ÷ connected calls, by language and outlet type |
| **Average order value** | Suggested quantity from cycle demand; one cross-sell with a factual reason; stock-shortfall follow-ups so demand isn't lost | AOV, lines per order, cross-sell acceptance |
| **Assortment penetration** | Cross-sell rules target SKUs the outlet doesn't stock (Livon, Oats) or a better pack (500 ml trade-up) | distinct SKUs per outlet per month, new-SKU trial and repeat |
| **Cost per order** | ~₹26 vs ~₹54 in the base case; falls further with the rule fast path and negotiated voice rates | all-in cost per order, human escalation rate |

## Value beyond orders

- **Demand sensing.** Every out-of-stock request is logged as unmet demand per distributor and SKU, giving supply teams early signals.
- **Market intelligence.** Competitor promotions mentioned on calls are captured as structured insights (CS19), by city.
- **Service recovery.** Complaints reach a human within 24 hours with the order record attached, so problems with distributors surface early.
- **Data quality.** Wrong-number calls raise master-data fixes automatically.

## How to prove it

Run a 6–8 week A/B pilot with one distributor: matched outlets get the AI agent or the current process.
Primary metric: order value per outlet per week. Guardrail metrics: complaint rate, DNC opt-outs,
order accuracy (returns or disputes). Replace every assumption in `scripts/impact_model.py` with pilot actuals.
