# Data issues found and how the prototype handles them

The brief asks candidates to work with *imperfect and interconnected* data. These issues were found by
profiling every sheet (`core/data.py`, plus ad-hoc checks).

| # | Issue | Evidence | Handling |
|---|---|---|---|
| 1 | **The brief's sample call targets a Do-Not-Call retailer** | "Sharma ji" = R001 Sharma Traders, whose `Do_Not_Call_Flag = Yes` | R001 is blocked before dialling (test X1). The sample conversation is reproduced with R003 instead (test X2). |
| 2 | **The sample call doesn't match R001's history** | R001 has never bought Parachute 500 ml (P001) or Saffola Gold 1 L (P006); its Saffola Gold history is the **5 L** pack (P007) | Recommendations come only from actual history; the "10 litres" ambiguity is resolved by asking, with the pack the retailer usually buys as the default. |
| 3 | **"10 litres" of Saffola Gold has two valid readings** | P006 = 1 L pack, P007 = 5 L pack; README says 10 litres = 10 units of the 1 L pack | Treated as a volume, and the agent asks "1 L × 10 or 5 L × 2?" rather than assuming the README's reading for every outlet. |
| 4 | **No box/case conversion exists** | Product_Master has `Selling_Unit` (piece/sachet/pack) and `MOQ_Units = 1` for all SKUs, but no case size | "Box/peti/dabba" always triggers a clarification; if the retailer defines the box ("ek box mein 12"), that definition is used and read back (CS07, S5). |
| 5 | **README record counts are wrong** | Says 100 inventory rows (actual **200** = 10 distributors × 20 SKUs) and 20 scenarios (actual **19**) | Loader counts rows itself; tests cover all 19 workbook scenarios plus the 6 surprise scenarios. |
| 6 | **Retailer names are not unique** | e.g. "Ganesh Daily Needs" (R015, R025), "Gupta Stores" (R012, R027), "Mahalaxmi Mart" ×3 | Identification uses `Retailer_ID` / `Synthetic_Contact_ID`, never the name. |
| 7 | **Distributor coverage is geographically implausible** | D001 serves Jaipur, Lucknow, Delhi, Indore, Ahmedabad, Surat, Mumbai, Pune, Nagpur **and** Chennai | Mapping used as instructed (data-use principle 2); flagged for production, where distributor territories should drive stock checks. |
| 8 | **Shop-level vs SKU-level recency disagree** | Each retailer has exactly 10 SKUs with different last-order dates; the most recent order is often recent while several SKUs are overdue | Calling rule uses both shop-level recency **and** the value of overdue SKUs (see business_logic §1). |
| 9 | **Stock snapshot date ≠ today** | All inventory `Last_Updated = 2026-11-20`; `Days_Since_Last_Order` is measured from the same date | 20 Nov 2026 is used as "today" for consistent maths; production must refresh stock before each call. |
| 10 | **Out-of-stock SKUs in purchase history** | 16 distributor–SKU pairs have 0 units; 43 are "Low stock" (≤ 15) | Never pitched; if requested, the agent offers one in-stock alternative and logs the unmet demand. |
| 11 | **Stock status is a derived field** | `Stock_Status` follows units (0 = Out of stock, 1–15 = Low stock) | The agent trusts `Available_Stock_Units` and recomputes status after reservations. |
| 12 | **Preferred language duplicated across sheets** | `Retailer_Master.Preferred_Language` and `Retailer_Preferences.Preferred_Language` (consistent today) | Preferences sheet wins; any mismatch is surfaced as a warning in the call plan. |
| 13 | **Language mix needs more than Hindi** | 70 of 100 retailers prefer Tamil, Gujarati, Marathi, Telugu, Kannada, Malayalam, Bengali, Odia or Assamese | Both modes converse in all of them: the offline engine has native-script understanding and replies for every language (`core/indic.py`, `agent/phrases.py`), and the mic and neural voice follow the call language. |
