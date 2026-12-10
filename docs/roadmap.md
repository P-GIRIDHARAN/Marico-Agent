# E. Future roadmap: prototype to production

## Phase 1: Pilot-ready (6–8 weeks)

| Area | Work |
|---|---|
| Telephony | Carrier/CPaaS integration with consented numbers; DLT/TRAI compliance for commercial calls; calling-hours limits; call recording with disclosure |
| Voice quality | Streaming ASR/TTS with barge-in; custom vocabulary for brand and pack names ("Parachute Advansed", "Set Wet", "Livon"); Indic TTS voice; latency target < 1.2 s per turn |
| Integration | Read-only connection to the distributor management system for live stock and price; order push with acknowledgement and idempotency; retailer master sync |
| Conversation | Hybrid router (rule fast path → LLM); LLM evaluation harness running the scenario suite on every prompt or model change; red-teaming for prompt injection and abuse |
| Operations | Human desk for escalations and complaints with a 24 h SLA; QA sampling of 5% of calls; daily dashboard |
| Pilot | One distributor, ~1,000 outlets, Hindi + one southern language, A/B against current telecalling |

## Phase 2: Scale (3–6 months)

- **All 10 languages**, regional voice pods, dialect-aware ASR fine-tuning on pilot audio.
- **Learning recommendations:** replace heuristic quantity and cross-sell rules with models trained on
  accept/decline outcomes; keep the rules as guardrails and explanations.
- **Schemes done right:** read approved trade schemes from the source system so the agent can *state* valid
  offers, still never invent one.
- **Omnichannel:** WhatsApp order summary and confirmation link after every call; WhatsApp as a fallback for
  unanswered calls; missed-call-to-callback.
- **Smarter dialling:** answer-probability models per outlet and hour; peak shaving across windows.
- **Credit and collections awareness:** check outstanding dues and credit limits before confirming; route to
  a human when blocked.

## Phase 3: Intelligent sales channel (6–12 months)

- Field-force integration: AI handles routine replenishment; reps focus on new outlets, problem accounts
  and merchandising, with the AI's call notes in their app.
- Demand sensing: unmet-demand and competitor signals feed supply planning and trade marketing.
- Launch campaigns: new-SKU introductions to targeted outlets with trial offers and follow-ups.
- Retailer self-serve: inbound "call to order" on the same agent.

## Non-functional requirements

| Requirement | Target |
|---|---|
| Order accuracy (no wrong SKU/qty after confirmation) | ≥ 99.5% |
| Turn latency (end of speech → start of reply) | p50 < 1.0 s, p95 < 1.8 s |
| Availability in calling windows | 99.9% |
| Data protection | DPDP Act 2023 compliant: consent records, purpose limitation, retention policy, Indian data residency for call audio |
| Auditability | every order linked to call recording, transcript, tool log and confirmation utterance |
| Human fallback | always available; escalations visible in the rep's queue within 1 minute |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Retailer distrust of AI calls | disclose AI upfront, human on request, consistent voice, short calls |
| ASR errors on numbers and SKUs | confidence gating, explicit read-back, SKU disambiguation, custom vocabulary |
| Overselling at a distributor | atomic stock reservation at confirmation; nightly reconciliation |
| LLM saying something unapproved | tools enforce all commercial rules; prompt forbids unapproved claims; evaluation suite gates releases |
| Regulatory change | consent and DND checks centralised in the dialer; region-specific calling rules |
| Distributor adoption | orders land in their existing system; pilot shows fill-rate and order-value gains |
