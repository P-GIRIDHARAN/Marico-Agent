# C. Business logic: how the agent decides

All rules live in `core/rules.py` as plain functions with tunable constants, so a sales
manager can read, question and change them. Every recommendation shown in the console carries
the reason behind it.

## 1. When to call a retailer

| Check | Rule |
|---|---|
| Consent | Skip if `Do_Not_Call_Flag = Yes` or the retailer has asked not to be called (recorded live). |
| Due-ness | Call if days since the shop's last order ≥ **80%** of its `Purchase_Frequency_Days`, **or** if its overdue SKUs already add up to **≥ 50% of a typical order**. The second test matters because each SKU has its own last-order date: a shop that ordered oil 9 days ago may still be overdue on hair gel. |
| Timing | Dial inside `Preferred_Calling_Window`. A requested callback overrides it with the requested time. |
| Priority | `expected order value (₹'00) × urgency`, where urgency = average (days since order ÷ cycle) of the pitched SKUs, capped at 2. High-value, overdue shops are called first in each window. |
| Retries (dialer policy, production) | If a call goes unanswered: retry twice in the same window, then the next day's window. |

Today's list from the data: 89 of the 97 callable retailers are due; 3 are blocked by DNC (R001, R025, R082).

## 2. What products to recommend

For each SKU in the retailer's history:

1. **Due?** `Days_Since_Last_Order ÷ Purchase_Frequency_Days ≥ 0.8`.
2. **Available?** Stock > 0 at *this retailer's* distributor (from `Retailer_Master`). Out-of-stock SKUs
   are never pitched and are flagged in the plan.
3. **Score** = suggested qty × billing price × min(due ratio, 2), × 1.15 if the brand is in
   `Preferred_Brands`.

The top 2 are pitched in the opening ("last time you took X, shall I send Y this time?"), and the
3rd is offered once later if still relevant. If the retailer opens with their own need ("Parachute ka stock
kam hai"), the agent follows them and uses that brand's history instead.

## 3. How much to recommend

```
cycle demand   = Average_Monthly_Quantity × Purchase_Frequency_Days / 30
suggested qty  = round(0.7 × cycle demand + 0.3 × Last_Order_Quantity)
                 floored at the minimum order quantity, capped at available stock
```

*Why:* cycle demand is what the shop sells between visits; blending in the last order respects the
retailer's own habit and avoids sudden jumps. Example: avg 6/month, 28-day cycle, last order 6 →
0.7 × 5.6 + 0.3 × 6 = 5.7 → **6**.

When the retailer answers loosely:

| Retailer says | Agent does |
|---|---|
| "same as last time" / "pichhli baar jitna" | uses `Last_Order_Quantity` |
| "a few more than last time" / "thoda zyada" | asks for an exact number (CS11) |
| "ek darjan", "aadha darjan" | 12, 6 |
| "10 litre Saffola Gold" | asks: ten 1 L packs or two 5 L packs, noting which they usually buy |
| "2 box / peti / dabba" | asks for pieces (no box size in the data), or uses the retailer's own definition ("ek box mein 12") |
| more than stock | states what's available, offers that amount, logs a follow-up for the rest (CS13) |

### 3a. The call's ordering flow

1. **Regular shop: "same again?"** The agent names the (up to two) due, in-stock items and what the
   shop took last time, and asks whether to send the same again. "Yes" orders exactly
   `Last_Order_Quantity`. If that is more than the distributor holds, the stock check offers what is
   available. The blended *suggested qty* above is shown in the call brief and the sidebar as a guide;
   the call itself opens with last time's numbers because retailers recognise them.
2. **A regular product is out of stock.** For a due item at 0 stock, the agent says so and offers
   one substitute, once per call (`MAX_OOS_SUBS`), after the main items. The substitute is another
   pack of the same product, or another oil of the same category (coconut oil ↔ coconut oil, edible
   oil ↔ edible oil); foods and personal care get only another pack of the same product, since
   honey ↔ oats is not a substitute. The quantity keeps the same volume (9 × 200 ml → 4 × 500 ml),
   capped at stock (`unavailable_regulars()`, `equivalent_qty()`). Each offer is logged as a market insight.
3. **New outlet (no purchase history): brands first, then products.** The agent introduces the
   brands: the shop's stated preferred brands first, then by how much similar shops buy (same outlet
   type and segment, widened if fewer than 5). It asks which brand to start with; "you choose" picks
   the first. It then offers that brand's two best-selling in-stock products with price and a starter
   quantity: what similar shops typically order (median last order), capped at stock. If the shop
   declines, the agent moves to the next brand. After an order it offers one more brand, once
   (`brand_suggestions()`). New outlets are put on the call list with urgency 1.
   *The workbook has no retailer without history, so this path is tested by removing a retailer's
   history in a test copy (scenarios F3, F4: `no_history: true`).*

## 4. When to cross-sell

- Only from the mapped `Cross_Sell_Opportunity`; "No clear opportunity" means no cross-sell.
- **Once per call, after the main order**, never before the retailer's own needs are captured and never
  after a complaint or a "not interested".
- The SKU must be in stock and not already in the order.
- Each pitch uses a fact, not a claim:

| Opportunity | Offer | Reason given |
|---|---|---|
| Saffola Gold replenishment | the pack size the shop actually buys | their own purchase history |
| Parachute 200 ml → 500 ml trade-up | 500 ml alongside 200 ml | ~16% lower cost per ml (₹35 vs ₹42 per 100 ml billing) |
| Livon / Set Wet personal care | entry SKU (Livon Serum 50 ml first) | margin per piece (MRP − billing) |
| Saffola Oats | 500 g pack | margin and price point |

A "no" is accepted immediately and never repeated (CS14).

## 5. When to escalate to a human

| Trigger | Action |
|---|---|
| Retailer asks for a person / rep / manager | escalation record, callback in their window, call ends politely (CS10) |
| Complaint about a previous order (wrong/short/damaged) | complaint + high-priority escalation; recorded quantity attached for context; 24-hour SLA; then asks if they still want to order today (CS06) |
| Discount or scheme request | no discount promised; low-priority escalation so a rep can respond (CS08) |
| Two failed attempts to understand | apology + human callback (X6) |
| Wrong person / wrong number | nothing disclosed; master-data check raised (CS15) |
| LLM or system failure | polite handover + high-priority callback |

## 6. Guardrails that never bend

- No quantity above distributor stock; no unknown SKU; no unclear unit.
- Order value = billing price × quantity; `discount_inr` is always 0.
- Full read-back + explicit "yes" before any order is created; any later edit forces a new read-back.
- Purchase history is only discussed after identity is confirmed.
- The agent says it is an AI and offers a human whenever asked.
