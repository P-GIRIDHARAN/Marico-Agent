"""Rule-based dialogue manager (no API key needed).

A state machine over the shared Tools: it understands Hinglish/English with core.nlu,
keeps one pending question at a time plus a queue of clarifications, and always routes
order changes through the order state machine. Used for offline demos, the regression
test suite, and as a fallback if the LLM is unavailable.
"""
from __future__ import annotations

import re

from core import nlu, rules
from core.nlu import ItemMention
from core import indic
from .phrases import GR, inr, say
from .tools import CallSession

CORRECTION_WORDS = ["nahi", "nahin", "no", "not", "change", "badal", "instead", "ki jagah", "make it",
                    "kar do", "kardo", "kar dijiye", "karo", "actually", "sorry", "galti", "wait",
                    "ruko", "update", "rather", "kar dena"]
YES_SOFT = ["haan", "han", "haa", "haanji", "hanji", "ji haan", "yes", "yeah", "yep", "ok", "okay",
            "theek hai", "thik hai", "theek", "sure", "confirm", "bilkul", "chalega", "done", "correct",
            "sahi hai", "bhej do", "bhej dijiye", "de do", "de dijiye", "kar do", "kar dijiye",
            "jaroor", "zaroor", "perfect", "fine", "alright", "go ahead", "please"]


YES_STRONG = ["haan", "han", "haa", "haanji", "hanji", "ji haan", "yes", "yeah", "yep",
              "theek hai", "thik hai", "bilkul", "sure", "dono", "both", "sab", "all of them", "wo bhi", "woh bhi"]


def _has(text, phrases):
    t = nlu.normalize(text)
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", t) for p in phrases)


class RuleAgent:
    def __init__(self, session: CallSession):
        self.s = session
        self.t = session.tools
        self.pending: dict | None = None
        self.queue: list[dict] = []
        self.focus_sku: str | None = None
        self.focus_family: str | None = None
        self.suggested: dict[str, int] = {}     # sku -> suggested qty still un-answered
        self.declined: set[str] = set()
        self.offered: set[str] = set()          # SKUs already pitched (never pitch twice)
        self.more_asked = False
        self.last_q = ""
        self.q_focus: str | None = None         # SKU the retailer just asked about ("send 3 of those")
        self.unclear = 0
        self.notes: list[str] = []              # lines to prepend to the next reply
        self.switched = False
        self.oos_subs = 0                       # out-of-stock regulars already offered a substitute
        self.brands_shown: set[str] = set()     # new outlet: brands whose products were suggested
        self.brand_more_asked = False

    # ------------------------------------------------------------------ helpers
    @property
    def L(self):
        return self.s.lang

    def nn(self):
        # "Sharma ji" style address only in Hindi/English; other languages use respectful verb forms
        a = self.s.plan["address_as"]
        return f" {a}" if a and self.L in ("hi", "en") else ""

    def nc(self):
        a = self.s.plan["address_as"]
        if self.L == "hi":
            return f"{a}, " if a else "जी, "
        return f"{a}, " if a and self.L == "en" else ""

    @property
    def G(self):
        return GR[self.L]

    def name(self, sku):
        p = self.s.store.product(sku)
        n = p["Product_Name"]
        if n == "Parachute Coconut Oil":
            n = "Parachute"
        elif n == "Nihar Naturals Coconut Oil":
            n = "Nihar"
        return f"{n} {p['Pack_Size']}"

    def unit(self, sku, n=2):
        su = self.s.store.product(sku)["Selling_Unit"]
        base = {"piece": "piece", "sachet": "sachet"}.get(su, "pack")
        word = self.G["units"][base]
        if self.L == "en" and n != 1:
            return word + "s"
        return word

    def qty_phrase(self, sku, q):
        return self.G["qty"].format(name=self.name(sku), q=q, unit=self.unit(sku, q))

    def join(self, parts, word="and"):
        if not parts:
            return ""
        if len(parts) == 1:
            return parts[0]
        return ", ".join(parts[:-1]) + f" {self.G[word]} " + parts[-1]

    def say(self, key, **kw):
        return say(key, self.L, **kw)

    DECLINABLE = {"suggest", "cross_sell", "oos", "stock_limit", "clarify_sku", "clarify_qty",
                  "clarify_unit", "clarify_volume", "confirm", "change", "complaint_continue", "brand"}

    def _declines_offer(self, text):
        """A bare "don't want" (வேண்டாம், వద్దు, ಬೇಡ, नको...) to a specific offer declines that offer
        rather than ending the call, once the retailer has something in the order or a question is open."""
        if not self.pending or self.pending["type"] not in self.DECLINABLE:
            return False
        toks = set(nlu.normalize(text).split())
        bare = toks <= {"nahi", "chahiye", "no", "abhi", "ji", "sir", "na", "thanks", "thank", "you", "bas", "itna"}
        return bare and (bool(self.s.order.lines) or self.pending["type"] != "suggest")

    def marico_named(self, text):
        """A Marico brand/product is explicitly named (generic 'coconut oil' does not count)."""
        return any(m.brand for m in nlu.parse_items(text, self.P()))

    def P(self):
        return self.s.store.products

    def last_qty(self, sku):
        h = self.s.store.history_for(self.s.rid, sku)
        return h["Last_Order_Quantity_Units"] if h else None

    def hist_skus(self):
        return {h["SKU_ID"] for h in self.s.store.retailer_history(self.s.rid)}

    def suggested_for(self, sku):
        for r in self.s.plan["recommendations"]:
            if r["sku"] == sku:
                return r["suggested_qty"]
        h = self.s.store.history_for(self.s.rid, sku)
        if h:
            st = self.s.store.stock(self.s.retailer["Distributor_ID"], sku)
            return rules.suggested_qty(h, int(self.s.store.prefs(self.s.rid).get("Purchase_Frequency_Days") or 30),
                                       st["available"])
        return None

    def reply(self, *parts):
        if self.pending and parts and parts[-1]:
            self.last_q = parts[-1]
        text = " ".join(p for p in list(self.notes) + list(parts) if p)
        self.notes = []
        text = re.sub(r"\s{2,}", " ", text).strip()
        self.s.log("agent", text)
        return text

    # ------------------------------------------------------------------ opening
    def opening(self) -> str:
        plan = self.s.plan
        if not plan["eligible"]:
            self.s.close("blocked_do_not_call")
            msg = (f"[Call blocked] {plan['retailer_name']} ({self.s.rid}) is on the Do-Not-Call list. "
                   "The agent will not dial this retailer.")
            self.s.log("system", msg)
            return msg
        self.s.lang = self.pref
        store = plan["retailer_name"]
        text = self.say("greet", nn=self.nn(), store=store)
        self.pending = {"type": "verify"}
        return self.reply(text)

    # ------------------------------------------------------------------ main entry
    @property
    def pref(self):
        return indic.LANG_CODES.get(self.s.plan["language"], "hi")

    def handle(self, text: str, confidence: float | None = None) -> str:
        if self.s.ended:
            return ""
        nlu.set_lang(self.pref)
        self.s.log("retailer", text, confidence=confidence)
        self._language(text)
        t = nlu.normalize(text)

        # ---- global intents (any stage) --------------------------------------
        if nlu.has_intent(text, "dnc"):
            self.t.mark_do_not_call(text)
            self.t.end_call("do_not_call")
            return self.reply(self.say("dnc"))
        if nlu.has_intent(text, "human"):
            self.t.escalate_to_human("retailer_requested_human", "normal")
            self.t.end_call("escalated")
            return self.reply(self.say("human", nn=self.nn(), window=self.s.plan["calling_window"]))
        if not self.s.identity_verified:
            return self._verify(text)
        if nlu.has_intent(text, "is_ai"):
            self.notes.append(self.say("is_ai"))
            return self.reply(self._reask() if self.pending else "")
        if nlu.has_intent(text, "what_is") and not nlu.mentions_product(text, self.P()):
            who = self.say("who_short")
            self.notes.append(who)
            return self.reply(self._reask() if self.pending else self.say("open"))
        if self.q_focus and not nlu.mentions_product(text, self.P()):
            fq, unit = nlu.free_quantity(text)
            sku, self.q_focus = self.q_focus, None
            if fq is not None and unit != "box":
                if self.pending and self.pending.get("type") == "suggest":
                    self.pending["items"].pop(sku, None)
                    self.suggested.pop(sku, None)
                    if not self.pending["items"]:
                        self.pending = None
                msgs = [self.say("noted", items=self.qty_phrase(sku, fq))] if self._set(sku, fq) else []
                nxt = self._reask() if (self.pending and self.pending.get("type") == "suggest") else self._next()
                return self.reply(*msgs, nxt)
        if nlu.has_intent(text, "complaint") and not (self.pending and self.pending["type"] == "confirm"
                                                      and not _has(text, ["complaint", "shikayat"])):
            return self._complaint(text)
        if confidence is not None and confidence < 0.6 and (
                nlu.mentions_product(text, self.P()) or re.search(r"\d", t)
                or nlu.free_quantity(text)[0] is not None):
            return self.reply(self.say("low_conf"))
        if nlu.has_intent(text, "busy") and not nlu.mentions_product(text, self.P()) \
                and not (self.pending and self.pending["type"] in ("stock_limit", "callback_offer")):
            return self._busy(text)
        if (nlu.has_intent(text, "competitor") or nlu.has_intent(text, "not_interested")) \
                and not self.marico_named(text) and _has(text, ["stock full", "stock bhara", "maal hai",
                                                                         "stocked up", "full hai"]):
            return self._not_interested(text)
        if nlu.has_intent(text, "discount"):
            self.t.escalate_to_human("discount_request: " + text, "low")
            self.notes.append(self.say("discount", nc=self.nc()))
            return self.reply(self._reask() if self.pending else self._next())
        if (nlu.has_intent(text, "not_interested") or nlu.has_intent(text, "competitor")) \
                and not self.marico_named(text) and not self._declines_offer(text) and not (
                self.pending and self.pending["type"] in ("cross_sell",)
                and not nlu.has_intent(text, "competitor")):
            return self._not_interested(text)
        if nlu.has_intent(text, "price") or nlu.has_intent(text, "sizes") or \
                (nlu.has_intent(text, "stock_q") and "?" in text or _has(text, ["available hai kya", "stock hai kya", "is it available", "do you have"])):
            ans = self._question(text)
            if ans:
                self.notes.append(ans)
                follow = self.say("how_many") \
                    if not self.pending or self.pending["type"] in ("open",) else ""
                return self.reply(follow)

        # ---- pending question ----------------------------------------------------
        if self.pending:
            handler = getattr(self, "_p_" + self.pending["type"], None)
            if handler:
                out = handler(text)
                if out is not None:
                    self.unclear = 0
                    return out
        # ---- free-form ------------------------------------------------------------
        out = self._free(text)
        if out is not None:
            self.unclear = 0
            return out
        return self._unclear()

    # ------------------------------------------------------------------ language
    def _language(self, text):
        """Follow the retailer's language: script of what they said, explicit requests
        ("English mein baat karo", "இங்கிலீஷ்ல பேசலாமா"), or clearly English sentences."""
        target, explicit = None, False
        norm = nlu.normalize(text).split()
        named = [indic.LANGUAGE_WORDS[w] for w in norm if w in indic.LANGUAGE_WORDS]
        sc = indic.script_of(text)
        if named and not nlu.mentions_product(text, self.P()):
            target, explicit = named[-1], True
        elif sc in indic.BLOCKS:
            target = "as" if sc == "bn" and (self.pref == "as" or indic.has_assamese_letters(text)) else sc
        elif sc == "deva":
            target = "mr" if self.pref == "mr" else "hi"
        elif sc == "latin":
            toks = re.findall(r"[a-z']+", (text or "").lower())
            en = sum(t in nlu.EN_MARKERS for t in toks)
            hi = sum(t in nlu.HI_MARKERS for t in toks)
            if self.L != "en" and en >= 2 and en > hi * 1.5:
                target = "en"
            elif self.L == "en" and hi >= 2 and hi > en * 1.5:
                target = "hi"
        if target and target != self.L and target in GR:
            self.s.lang = target
            self.s.event("language_switch", {"to": target}, {"ok": True})
            if explicit:
                self.notes.append(say("switched", target))

    # ------------------------------------------------------------------ verify
    def _verify(self, text):
        store = self.s.plan["retailer_name"]
        if nlu.has_intent(text, "wrong_party") and _has(text, ["wrong number", "galat number", "rong number", "no such", "aisa koi", "koi nahi hai", "this is not", "yeh nahi", "ye nahi", "not this"]):
            self.t.log_wrong_party(text)
            self.t.end_call("wrong_party")
            return self.reply(self.say("wrong_party"))
        if _has(text, ["owner nahi", "malik nahi", "seth nahi", "not available", "bahar gaye", "nahi hain abhi",
                       "ghar gaye", "abhi nahi hain", "is not here", "isn't here", "not here"]):
            self.t.schedule_callback(text or "later", "owner_not_available")
            self.t.end_call("callback")
            return self.reply(self.say("owner_absent"))
        if nlu.has_intent(text, "busy") and not nlu.mentions_product(text, self.P()):
            self.t.verify_identity(True)
            return self._busy(text)
        if nlu.has_intent(text, "what_is"):
            return self.reply(self.say("who", store=store))
        if nlu.is_no(text) and not nlu.mentions_product(text, self.P()) and not _has(text, ["stock kam", "kam hai"]):
            self.t.log_wrong_party(text)
            self.t.end_call("wrong_party")
            return self.reply(self.say("wrong_party"))
        if _has(text, ["hello", "helo", "namaste", "namaskar", "hi"]) and not _has(
                text, YES_SOFT + ["ji", "bataiye", "boliye", "speaking"]):
            return self.reply(self.say("who", store=store))
        if _has(text, YES_SOFT + ["ji", "bataiye", "boliye", "bolo", "speaking", "haan ji",
                                  "yes speaking", "haanji", "hanji", "ha"]) or nlu.mentions_product(text, self.P()):
            self.t.verify_identity(True)
            self.pending = None
            intro = self.say("verified_intro_new" if self.s.plan.get("new_outlet") else "verified_intro", nn=self.nn())
            if nlu.has_intent(text, "not_interested") or nlu.has_intent(text, "competitor"):
                return self._not_interested(text)
            ms = nlu.parse_items(text, self.P())
            if ms and any(m.qty is not None or m.unit_issue or m.relative in ("same", "more_n") for m in ms):
                return self._apply_and_continue(ms, text)
            if ms:
                return self.reply(self._focus_pitch(ms[0]))
            return self.reply(intro, self._pitch())
        self.unclear += 1
        if self.unclear >= 2:
            self.t.end_call("no_order")
            return self.reply(self.say("goodbye", nn=""))
        return self.reply(self.say("who", store=store))

    # ------------------------------------------------------------------ pitch
    def _pitch(self):
        """Regular shop: "last time you took X and Y, shall I send the same again?" (last quantities;
        a quantity above stock is caught by the stock check and the available amount offered).
        New outlet (no history): introduce brands first."""
        if self.s.plan.get("new_outlet"):
            return self._brand_intro()
        items = [x for x in self.s.plan["pitch"] if x["sku"] not in self.s.order.lines]
        if not items:
            sub = self._regular_substitute()
            if sub:
                return sub
            self.pending = {"type": "open"}
            return self.say("open")
        self.suggested = {x["sku"]: x["last_qty"] for x in items}
        self.offered |= set(self.suggested)
        f = [self.qty_phrase(x["sku"], x["last_qty"]) for x in items]
        self.pending = {"type": "suggest", "items": dict(self.suggested)}
        self.focus_sku = items[0]["sku"]
        if len(items) >= 2:
            return self.say("pitch2", f1=f[0], f2=f[1])
        return self.say("pitch1", f1=f[0])

    # ------------------------------------------------------------------ out-of-stock regulars
    def _regular_substitute(self):
        """A product this shop regularly buys is out of stock: say so and offer the in-stock substitute
        (volume-matched quantity), at most MAX_OOS_SUBS times per call."""
        if self.oos_subs >= rules.MAX_OOS_SUBS:
            return None
        for u in self.s.plan.get("unavailable", []):
            if not u["due"] or u["sku"] in self.offered or u["sku"] in self.declined:
                continue
            alt = next((a for a in u.get("alternatives") or [] if a["sku"] not in self.s.order.lines
                        and a["sku"] not in self.declined), None)
            if not alt:
                continue
            self.offered.add(u["sku"])
            self.oos_subs += 1
            self.t.check_stock(u["sku"])
            self.t.log_market_insight(f"Regular SKU out of stock: {u['sku']} ({self.name(u['sku'])}) at "
                                      f"{self.s.retailer['Distributor_ID']}; offered {alt['sku']} x {alt['qty']} instead")
            self.pending = {"type": "oos", "sku": u["sku"], "qty": u["last_qty"], "alts": [alt],
                            "alt_sku": alt["sku"], "alt_qty": alt["qty"], "proactive": True}
            return self._oos_regular_line(self.pending)
        return None

    def _oos_regular_line(self, q):
        return self.say("oos_regular", name=self.name(q["sku"]), alt=self.name(q["alt_sku"]), qty=q["alt_qty"],
                        unit=self.unit(q["alt_sku"], q["alt_qty"]))

    # ------------------------------------------------------------------ new outlet: brands, then products
    def _brand_intro(self):
        bs = self.s.plan.get("brand_suggestions") or []
        if not bs:
            self.pending = {"type": "open"}
            return self.say("open")
        self.pending = {"type": "brand", "brands": [b["brand"] for b in bs]}
        return self.say("brand_intro", brands=self.join([b["brand"] for b in bs]),
                        top=self.join([b["brand"] for b in bs[:2]]))

    def _brand_products(self, brand):
        b = next((x for x in self.s.plan.get("brand_suggestions") or [] if x["brand"].lower() == brand.lower()), None)
        self.brands_shown.add(brand)
        if not b:
            self.pending = {"type": "open"}
            return self.say("brand_open", brand=brand)
        items = {p["sku"]: p["qty"] for p in b["products"]
                 if p["sku"] not in self.s.order.lines and p["sku"] not in self.declined}
        if not items:
            self.pending = {"type": "open"}
            return self.say("brand_open", brand=brand)
        self.suggested = dict(items)
        self.offered |= set(items)
        self.focus_sku = next(iter(items))
        self.pending = {"type": "suggest", "items": dict(items), "brand": b["brand"]}
        names = self.join([f"{self.name(p['sku'])} (₹{inr(p['price'])})" for p in b["products"] if p["sku"] in items])
        return self.say("brand_products", brand=b["brand"], items=names,
                        sugg=self.join([self.qty_phrase(s_, q_) for s_, q_ in items.items()]))

    def _next_brand(self):
        """Offer one more brand the shop has not seen yet (new outlets only)."""
        rest = [b["brand"] for b in self.s.plan.get("brand_suggestions") or [] if b["brand"] not in self.brands_shown]
        if not rest:
            return None
        self.pending = {"type": "brand", "brands": rest, "more": True}
        return self.say("brand_more", brand=rest[0])

    def _p_brand(self, text):
        q = self.pending
        ms = nlu.parse_items(text, self.P())
        if ms and any(m.qty is not None or m.unit_issue or m.relative or m.negated for m in ms):
            self.pending = None
            return self._apply_and_continue(ms, text)
        brand = next((nlu.BRAND_NAMES.get(m.brand or "") for m in ms if m.brand), None)
        if not brand and ms and ms[0].candidates:
            brand = self.P()[ms[0].candidates[0]]["Brand"]
        if brand:
            return self.reply(self._brand_products(brand))
        if nlu.is_no(text) or nlu.has_intent(text, "done"):
            self.pending = None
            if self.s.order.lines:
                return self.reply(self.say("xs_declined"), self._next())
            return self._not_interested(text)
        if _has(text, YES_SOFT + ["aap batao", "aap bataiye", "you suggest", "koi bhi", "any", "suggest", "kuch bhi"]):
            return self.reply(self._brand_products(q["brands"][0]))
        return None

    def _focus_pitch(self, m: ItemMention):
        """Retailer opened with a brand/product ('Parachute ka stock kam hai')."""
        fam_skus = m.candidates or []
        hist = [h for h in self.s.store.retailer_history(self.s.rid) if h["SKU_ID"] in fam_skus]
        hist = [h for h in hist if self.s.store.stock(self.s.retailer["Distributor_ID"], h["SKU_ID"])["available"] > 0]
        if not hist:
            brand = nlu.BRAND_NAMES.get(m.brand or "", "")
            self.focus_family = m.family
            self.pending = {"type": "open"}
            return self.say("brand_open", brand=brand or "Marico")
        hist.sort(key=lambda h: -h["Average_Monthly_Quantity_Units"])
        hist = hist[:2]
        self.suggested = {h["SKU_ID"]: h["Last_Order_Quantity_Units"] for h in hist}
        for sku, q in list(self.suggested.items()):
            avail = self.s.store.stock(self.s.retailer["Distributor_ID"], sku)["available"]
            self.suggested[sku] = min(q, avail)
        self.pending = {"type": "suggest", "items": dict(self.suggested)}
        self.offered |= set(self.suggested)
        self.focus_sku, self.focus_family = hist[0]["SKU_ID"], m.family
        frags = self.join([self.qty_phrase(h["SKU_ID"], h["Last_Order_Quantity_Units"]) for h in hist])
        return self.say("focus_pitch", nn=self.nn(), frags=frags)

    # ------------------------------------------------------------------ item application
    def _apply_and_continue(self, ms, text, prefix=None):
        msgs = self._apply(ms, text)
        return self.reply(*(([prefix] if prefix else []) + msgs + [self._next()]))

    def _apply(self, ms: list[ItemMention], text: str, pre_added=None) -> list[str]:
        """Apply parsed mentions to the order. Returns spoken confirmations; queues clarifications."""
        added, msgs = list(pre_added or []), []
        for m in ms:
            if m.family:
                self.focus_family = m.family
            if m.negated:
                hit = [c for c in m.candidates if c in self.s.order.lines]
                for c in hit:
                    self.t.remove_item(c)
                    msgs.append(self.say("removed", name=self.name(c)))
                for c in m.candidates:
                    self.suggested.pop(c, None)
                    self.declined.add(c)
                continue
            if m.unit_issue == "volume":
                self._queue_volume(m)
                continue
            if m.sku is None and len(m.candidates) > 1:
                in_order = [c for c in m.candidates if c in self.s.order.lines]
                if len(in_order) == 1 and not m.size_given and not m.size_hint:
                    m.sku = in_order[0]
            if m.sku is None:
                if len(m.candidates) > 1:
                    self.queue.append({"type": "clarify_sku", "candidates": m.candidates, "qty": m.qty,
                                       "unit_issue": m.unit_issue, "relative": m.relative, "family": m.family})
                continue
            sku = m.sku
            self.focus_sku = sku
            self.suggested.pop(sku, None)
            if m.unit_issue == "box":
                self.queue.append({"type": "clarify_unit", "sku": sku, "n": m.qty})
                continue
            if m.relative == "vague":
                self.queue.append({"type": "clarify_qty", "sku": sku})
                continue
            qty = m.qty
            if m.relative == "same":
                qty = self.last_qty(sku)
                if qty is None:
                    self.queue.append({"type": "clarify_qty", "sku": sku})
                    continue
            if qty is None:
                self.queue.append({"type": "clarify_qty", "sku": sku, "default": self.suggested_for(sku)})
                continue
            if m.relative == "more_n" and sku in self.s.order.lines:
                qty = self.s.order.lines[sku] + qty
            ok = self._set(sku, qty)
            if ok:
                added.append(self.qty_phrase(sku, qty))
        if added:
            msgs.insert(0, self.say("noted", items=self.join(added)))
        return msgs

    def _set(self, sku, qty) -> bool:
        r = self.t.set_item_quantity(sku, int(qty), "units")
        if r.get("ok"):
            self.focus_sku = sku
            return True
        err = r.get("error")
        if err == "exceeds_stock":
            self.queue.insert(0, {"type": "stock_limit", "sku": sku, "avail": r["available"], "requested": qty})
        elif err == "out_of_stock":
            alts = rules.alternatives(self.s.store, self.s.retailer["Distributor_ID"], sku)
            self.queue.insert(0, {"type": "oos", "sku": sku, "qty": qty, "alts": alts})
        elif err == "below_moq":
            self.queue.insert(0, {"type": "clarify_qty", "sku": sku})
        return False

    def _queue_volume(self, m: ItemMention):
        opts = []
        for sku in m.candidates:
            unit, size = nlu.size_of(self.P()[sku])
            if m.volume and m.volume % size == 0:
                opts.append((sku, int(m.volume // size)))
        if not opts:
            self.queue.append({"type": "clarify_sku", "candidates": m.candidates, "qty": None,
                               "family": m.family})
            return
        self.queue.append({"type": "clarify_volume", "options": opts, "volume": m.volume, "family": m.family})

    # ------------------------------------------------------------------ next step
    def _next(self) -> str:
        if self.queue:
            q = self.queue.pop(0)
            return self._ask(q)
        # due items not yet ordered: offered ONCE, together, in a single question
        rem = {k: v for k, v in self.suggested.items() if k not in self.s.order.lines and k not in self.declined}
        if not self.more_asked:
            for x in self.s.plan["pitch"]:
                if x["sku"] not in self.s.order.lines and x["sku"] not in self.declined \
                        and x["sku"] not in self.offered:
                    rem.setdefault(x["sku"], x["last_qty"])
        if rem and not self.more_asked and (self.s.order.lines or self.pending is None):
            self.more_asked = True
            self.offered |= set(rem)
            self.suggested = {}
            self.pending = {"type": "suggest", "items": rem, "more": True}
            names = self.join([self.name(k) for k in rem])
            verb = {"hi": ("है" if len(rem) == 1 else "हैं"), "en": ("is" if len(rem) == 1 else "are")}.get(self.L, "")
            return self.say("suggest_more", names=names, verb=verb,
                            sugg=self.join([self.qty_phrase(k, v) for k, v in rem.items()]))
        self.suggested = {}
        if self.s.order.lines:
            sub = self._regular_substitute()
            if sub:
                return sub
            if self.s.plan.get("new_outlet") and not self.brand_more_asked:
                self.brand_more_asked = True
                nb = self._next_brand()
                if nb:
                    return nb
        if self.s.order.lines and not self.s.cross_sell_offered:
            xs = rules.cross_sell(self.s.store, self.s.rid, exclude=self.declined, order_skus=set(self.s.order.lines))
            if xs:
                self.t.get_cross_sell()
            self.t.mark_cross_sell_offered()
            if xs:
                return self._ask_cross_sell(xs)
        if self.s.order.lines:
            return self._read_back()
        self.pending = {"type": "open"}
        return self.say("open")

    def _ask_cross_sell(self, xs):
        sku, qty = xs["sku"], xs["qty"]
        p = self.P()[sku]
        self.pending = {"type": "cross_sell", "sku": sku, "qty": qty}
        if xs["key"] == "xs_saffola_gold":
            if xs["in_history"]:
                last = self.last_qty(sku)
                return self.say("xs_saffola_gold", name=self.name(sku), last=last, unit=self.unit(sku, last),
                                qty=qty, unit2=self.unit(sku, qty))
            return self.say("xs_saffola_gold_new", name=self.name(sku), price=p["Distributor_Billing_Price_INR"],
                            mrp=p["MRP_INR"], qty=qty, unit2=self.unit(sku, qty))
        if xs["key"] == "xs_tradeup":
            p200 = rules.per_100(self.P()["P002"])
            p500 = rules.per_100(self.P()["P001"])
            return self.say("xs_tradeup", pct=round((p200 - p500) / p200 * 100), p500=f"{p500:.0f}",
                            p200=f"{p200:.0f}", qty=qty)
        key = "xs_personal_care" if xs["key"] == "xs_personal_care" else "xs_oats"
        return self.say(key, name=self.name(sku), price=p["Distributor_Billing_Price_INR"], mrp=p["MRP_INR"],
                        margin=p["MRP_INR"] - p["Distributor_Billing_Price_INR"], qty=qty)

    def _read_back(self):
        r = self.t.read_back_order()
        lines = [self.qty_phrase(l["sku_id"], l["quantity_units"]) for l in r["lines"]]
        self.pending = {"type": "confirm"}
        return self.say("read_back", nc=self.nc(), lines=self.join(lines), total=inr(r["order_value_inr"]))

    def _ask(self, q) -> str:
        self.pending = q
        typ = q["type"]
        if typ == "clarify_sku":
            cands = q["candidates"]
            fam = nlu.FAMILIES.get(q.get("family") or "", (None, None, None))[2]
            if not fam:
                brands = {self.P()[c]["Brand"] for c in cands}
                fam = " / ".join(sorted(brands))
            same_name = len({self.P()[c]["Product_Name"] for c in cands}) == 1
            opts = [self.P()[c]["Pack_Size"] if same_name else self.name(c) for c in cands]
            opts_s = self.join(opts, "or")
            usual = [c for c in cands if c in self.hist_skus()]
            if len(usual) == 1:
                q["default"] = usual[0]
                return self.say("clarify_sku_hist", family=fam, options=opts_s, usual=self.name(usual[0]))
            return self.say("clarify_sku", family=fam, options=opts_s)
        if typ == "clarify_volume":
            parts = []
            for sku, n in q["options"]:
                size = self.P()[sku]["Pack_Size"]
                parts.append(self.G["vol"].format(size=size, n=n, unit=self.unit(sku, n)))
            opts = f" {self.G['or']} ".join(parts)
            vol = f"{q['volume'] / 1000:g}"
            usual = [s for s, _ in q["options"] if s in self.hist_skus()]
            if usual:
                return self.say("clarify_volume", vol=vol, opts=opts, usual=self.P()[usual[0]]["Pack_Size"])
            return self.say("clarify_volume_nohist", vol=vol, opts=opts)
        if typ == "clarify_unit":
            return self.say("clarify_box", name=self.name(q["sku"]))
        if typ == "clarify_qty":
            sku = q["sku"]
            last = self.last_qty(sku)
            if q.get("default") and last:
                return self.say("ask_qty_default", name=self.name(sku), last=last, qty=q["default"])
            if last:
                return self.say("clarify_qty_last", name=self.name(sku), last=last, unit=self.unit(sku, last))
            return self.say("clarify_qty", name=self.name(sku), unit=self.unit(sku))
        if typ == "stock_limit":
            sku = q["sku"]
            return self.say("stock_limit", name=self.name(sku), avail=q["avail"], unit=self.unit(sku, q["avail"]),
                            rest=q["requested"] - q["avail"])
        if typ == "oos":
            sku = q["sku"]
            if q.get("proactive"):
                return self._oos_regular_line(q)
            self.offered.add(sku)
            self.t.check_stock(sku)
            self.t.log_market_insight(f"Unmet demand: retailer asked for {q.get('qty') or '?'} x {sku} "
                                      f"({self.name(sku)}), out of stock at {self.s.retailer['Distributor_ID']}")
            if q["alts"]:
                alt = q["alts"][0]
                qty = min(q.get("qty") or self.suggested_for(alt["sku"]) or 1, alt["available"])
                q["alt_sku"], q["alt_qty"] = alt["sku"], qty
                return self.say("oos_alt", name=self.name(sku), alt=self.name(alt["sku"]), qty=qty,
                                unit=self.unit(alt["sku"], qty))
            self.pending = None
            return self.say("oos_none", name=self.name(sku)) + " " + self._next()
        return ""

    # ------------------------------------------------------------------ pending handlers
    def _is_correction(self, text):
        q, _ = nlu.free_quantity(text)
        return q is not None and _has(text, CORRECTION_WORDS) and not nlu.mentions_product(text, self.P())

    def _old_qty_target(self, text):
        """'10 nahi 15' / '10 ki jagah 15' / 'instead of 10, 15': the line whose qty is 10."""
        toks = nlu.words_to_digits(nlu.normalize(text).split())
        nums = [int(x) for x in toks if x.isdigit()]
        if len(nums) >= 2:
            old = nums[0]
            hits = [k for k, v in self.s.order.lines.items() if v == old]
            if len(hits) == 1:
                return hits[0]
        return None

    def _apply_correction(self, text):
        q, unit = nlu.free_quantity(text)
        sku = self._old_qty_target(text) or (self.focus_sku if self.focus_sku in self.s.order.lines else (
            list(self.s.order.lines)[-1] if self.s.order.lines else None))
        if not sku:
            return None
        if unit == "box":
            self.queue.insert(0, {"type": "clarify_unit", "sku": sku, "n": q})
            return []
        if self._set(sku, q):
            return [self.say("updated", name=self.name(sku), qty=q, unit=self.unit(sku, q))]
        return []

    def _retry(self, q):
        """Re-ask a clarification once; on the second miss, drop that item instead of guessing."""
        q["tries"] = q.get("tries", 0) + 1
        if q["tries"] >= 2:
            self.pending = None
            drop = self.say("retry_drop")
            return self.reply(drop, self._next())
        pre = self.say("retry_pre")
        return self.reply(pre, self._ask(q))

    def _p_suggest(self, text):
        items = self.pending["items"]
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        yes = _has(text, YES_SOFT) and not (nlu.is_no(text) and not ms)
        if self._is_correction(text) and not ms and (self._old_qty_target(text) or
                                                     (nlu.is_no(text) and self.s.order.lines and self.pending.get("more"))):
            # "10 nahi 15 kar do" refers to an existing order line, not to the new suggestion
            msgs = self._apply_correction(text) or []
            if nlu.is_no(text) and not self._old_qty_target(text):
                for s_ in items:
                    self.declined.add(s_)
                self.pending = None
                return self.reply(*msgs, self._next())
            return self.reply(*msgs, self._ask_suggest_again(items))
        if self._is_correction(text) and not ms and len(items) == 1:
            sku = next(iter(items))
            q, unit = nlu.free_quantity(text)
            self.pending = None
            if unit == "box":
                self.queue.append({"type": "clarify_unit", "sku": sku, "n": q})
                return self.reply(self._next())
            msgs = [self.say("noted", items=self.qty_phrase(sku, q))] if self._set(sku, q) else []
            return self.reply(*msgs, self._next())
        if ms:
            mentioned = {c for m in ms for c in m.candidates}
            self.pending = None
            msgs = []
            strong = _has(text, YES_STRONG) and not _has(text, ["sirf", "only", "just"]) and not nlu.is_no(text)
            if strong:
                acc = [s for s in items if s not in mentioned]
                for sku in acc:
                    if self._set(sku, items[sku]):
                        msgs.append(self.qty_phrase(sku, items[sku]))
            for sku in items:
                if sku not in mentioned and not strong:
                    self.suggested.setdefault(sku, items[sku])
            out = self._apply(ms, text, pre_added=msgs)
            return self.reply(*out, self._next())
        q, unit = nlu.free_quantity(text)
        if q is not None and len(items) == 1:
            sku = next(iter(items))
            self.pending = None
            if unit == "box":
                self.queue.append({"type": "clarify_unit", "sku": sku, "n": q})
                return self.reply(self._next())
            msgs = [self.say("noted", items=self.qty_phrase(sku, q))] if self._set(sku, q) else []
            return self.reply(*msgs, self._next())
        if any(re.search(rf"\b{re.escape(p)}\b", nlu.normalize(text)) for p in nlu.VAGUE_PHRASES) and q is None:
            self.pending = None
            for sku in items:
                self.queue.append({"type": "clarify_qty", "sku": sku})
            return self.reply(self._next())
        if q is not None and len(items) > 1 and not yes:
            # "10" for two suggested items is ambiguous -> ask item by item
            self.pending = None
            for sku in items:
                self.queue.append({"type": "clarify_qty", "sku": sku, "default": items[sku]})
            return self.reply(self._next())
        if any(p in nlu.normalize(text) for p in nlu.VAGUE_PHRASES) and not yes:
            self.pending = None
            for sku in items:
                self.queue.append({"type": "clarify_qty", "sku": sku})
            return self.reply(self._next())
        if any(p in nlu.normalize(text) for p in nlu.SAME_PHRASES):
            yes = True
            items = {s: (self.last_qty(s) or q) for s, q in items.items()}
        if yes:
            self.pending = None
            ok = [self.qty_phrase(s, q) for s, q in items.items() if self._set(s, q)]
            for s in items:
                self.suggested.pop(s, None)
            pre = [self.say("noted", items=self.join(ok))] if ok else []
            return self.reply(*pre, self._next())
        if nlu.is_no(text):
            brand = self.pending.get("brand")
            self.pending = None
            for s in items:
                self.declined.add(s)
                self.suggested.pop(s, None)
            if brand:
                nb = self._next_brand()
                if nb:
                    return self.reply(self.say("xs_declined"), nb)
            if not self.s.order.lines and not self.pending:
                self.pending = {"type": "open"}
                return self.reply(self.say("xs_declined"), self.say("open"))
            return self.reply(self.say("xs_declined"), self._next())
        return None

    def _p_open(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if ms:
            self.pending = None
            if not any(m.qty is not None or m.relative or m.unit_issue or m.negated for m in ms) \
                    and len(ms) == 1 and ms[0].sku is None and ms[0].candidates:
                return self._apply_and_continue(ms, text)
            return self._apply_and_continue(ms, text)
        if nlu.is_no(text) or nlu.has_intent(text, "done"):
            if self.s.order.lines:
                self.pending = None
                return self.reply(self._read_back())
            return self._not_interested(text)
        if _has(text, YES_SOFT):
            return self.reply(self.say("tell_me"))
        return None

    def _p_clarify_sku(self, text):
        q = self.pending
        cands = q["candidates"]
        ms = nlu.parse_items(text, self.P(), focus_family=q.get("family"))
        if len(ms) > 1 or any(m.candidates and not set(m.candidates) & set(cands) for m in ms):
            # several items or a different product: treat as a fresh order instruction
            self.pending = None
            return self._apply_and_continue(ms, text)
        chosen = None
        for m in ms:
            inter = [c for c in m.candidates if c in cands]
            if len(inter) == 1:
                chosen, qty_here, m_here = inter[0], m.qty, m
                break
        if chosen is None:
            # sizes said alone: "500 wala", "bada wala"
            t = nlu.normalize(text)
            for c in cands:
                size = self.P()[c]["Pack_Size"].lower()
                num = size.split()[0]
                if re.search(rf"\b{re.escape(num)}\b", t) and (len(cands) < 4):
                    chosen, qty_here, m_here = c, None, None
                    break
            if chosen is None and _has(text, list(nlu.SMALL_WORDS)):
                chosen = min(cands, key=lambda c: nlu.size_of(self.P()[c])[1]); qty_here, m_here = None, None
            if chosen is None and _has(text, list(nlu.BIG_WORDS)):
                chosen = max(cands, key=lambda c: nlu.size_of(self.P()[c])[1]); qty_here, m_here = None, None
        if chosen is None and q.get("default") and _has(text, YES_SOFT) and not nlu.is_no(text):
            chosen, qty_here, m_here = q["default"], None, None
        if chosen is None:
            if (nlu.is_no(text) or nlu.has_intent(text, "done")) and not ms:
                self.pending = None
                return self.reply(self.say("xs_declined"), self._next())
            return self._retry(q)
        self.pending = None
        self.focus_sku = chosen
        qty = qty_here if qty_here is not None else q.get("qty")
        if q.get("unit_issue") == "box" or (m_here and m_here.unit_issue == "box"):
            self.queue.insert(0, {"type": "clarify_unit", "sku": chosen, "n": qty})
            return self.reply(self._next())
        if qty is None:
            fq, unit = nlu.free_quantity(text)
            # ignore the size number itself ("500 wala")
            size_num = self.P()[chosen]["Pack_Size"].split()[0]
            if fq is not None and str(fq) != size_num:
                qty = fq
        if q.get("relative") == "same":
            qty = self.last_qty(chosen)
        if qty is None:
            self.queue.insert(0, {"type": "clarify_qty", "sku": chosen, "default": self.suggested_for(chosen)})
            return self.reply(self._next())
        msgs = [self.say("noted", items=self.qty_phrase(chosen, qty))] if self._set(chosen, qty) else []
        return self.reply(*msgs, self._next())

    def _p_clarify_volume(self, text):
        q = self.pending
        t = nlu.normalize(text)
        chosen = None
        for sku, n in q["options"]:
            unit, size = nlu.size_of(self.P()[sku])
            lit = f"{size / 1000:g}"
            if re.search(rf"\b{re.escape(lit)}\s*(litre|liter|l|ltr)\b", t) or \
                    re.search(rf"\b{n}\s*(pack|packs|can|cans|piece|pieces|tin)\b", t):
                chosen = (sku, n)
                break
        if not chosen and _has(text, list(nlu.SMALL_WORDS) + ["chhote", "1 wala", "ek litre wale", "ek litre"]):
            chosen = min(q["options"], key=lambda o: nlu.size_of(self.P()[o[0]])[1])
        if not chosen and _has(text, list(nlu.BIG_WORDS) + ["5 wala", "paanch litre", "can"]):
            chosen = max(q["options"], key=lambda o: nlu.size_of(self.P()[o[0]])[1])
        if not chosen:
            if nlu.is_no(text) or nlu.has_intent(text, "done"):
                self.pending = None
                return self.reply(self.say("xs_declined"), self._next())
            return self._retry(q)
        self.pending = None
        sku, n = chosen
        # explicit pack count given in this answer overrides the conversion
        ms = nlu.parse_items(text, self.P(), focus_family=q.get("family"))
        for m in ms:
            if m.sku == sku and m.qty:
                n = m.qty
        msgs = [self.say("noted", items=self.qty_phrase(sku, n))] if self._set(sku, n) else []
        return self.reply(*msgs, self._next())

    def _p_clarify_unit(self, text):
        q = self.pending
        sku = q["sku"]
        t = nlu.normalize(text)
        toks = nlu.words_to_digits(t.split())
        nums = [int(x) for x in toks if x.isdigit()]
        has_box = any(x in nlu.BOX_WORDS for x in toks)
        if has_box and nums and _has(text, ["mein", "me", "per", "each", "of", "ka", "wala", "hote", "aate", "contains"]):
            # retailer defines the box: "ek box mein 12 piece" -> n_boxes x 12
            piece_idx = [i for i, x in enumerate(toks) if x in nlu.UNIT_WORDS and i and toks[i - 1].isdigit()]
            conv = int(toks[piece_idx[0] - 1]) if piece_idx else max(nums)
            n_boxes = q.get("n") or (min(nums) if len(nums) >= 2 else 1)
            qty = n_boxes * conv
            self.pending = None
            ok = self._set(sku, qty)
            line = f"{n_boxes} box × {conv} = {qty} {self.unit(sku, qty)}"
            return self.reply(*([self.say("noted", items=f"{self.name(sku)}: {line}")] if ok else []), self._next())
        fq, unit = nlu.free_quantity(text)
        if fq is not None and unit != "box":
            self.pending = None
            msgs = [self.say("noted", items=self.qty_phrase(sku, fq))] if self._set(sku, fq) else []
            return self.reply(*msgs, self._next())
        if (nlu.is_no(text) or nlu.has_intent(text, "done")) and fq is None:
            self.pending = None
            return self.reply(self.say("xs_declined"), self._next())
        return self._retry(q)

    def _p_clarify_qty(self, text):
        q = self.pending
        sku = q["sku"]
        t = nlu.normalize(text)
        if any(p in t for p in nlu.SAME_PHRASES) and self.last_qty(sku):
            qty = self.last_qty(sku)
        else:
            ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
            explicit = [m for m in ms if m.sku == sku and m.qty]
            if ms and not explicit and any(m.sku and m.sku != sku for m in ms):
                self.pending = None
                return self._apply_and_continue(ms, text)
            qty, unit = (explicit[0].qty, None) if explicit else nlu.free_quantity(text)
            if unit == "box":
                self.queue.insert(0, {"type": "clarify_unit", "sku": sku, "n": qty})
                self.pending = None
                return self.reply(self._next())
            if qty is None and q.get("default") and _has(text, YES_SOFT) and not nlu.is_no(text):
                qty = q["default"]
            if qty is None:
                if nlu.is_no(text) or nlu.has_intent(text, "done"):
                    self.pending = None
                    self.declined.add(sku)
                    return self.reply(self.say("xs_declined"), self._next())
                return self._retry(q)
        self.pending = None
        msgs = [self.say("noted", items=self.qty_phrase(sku, qty))] if self._set(sku, qty) else []
        return self.reply(*msgs, self._next())

    def _p_stock_limit(self, text):
        q = self.pending
        sku, avail = q["sku"], q["avail"]
        fq, _ = nlu.free_quantity(text)
        if fq is not None and fq <= avail:
            qty = fq
        elif fq is not None and fq > avail:
            return self._retry(q)
        elif _has(text, YES_SOFT) and not nlu.is_no(text):
            qty = avail
        elif nlu.is_no(text):
            self.pending = None
            self.declined.add(sku)
            return self.reply(self.say("xs_declined"), self._next())
        else:
            return None
        self.pending = None
        ok = self._set(sku, qty)
        if ok and q["requested"] > qty:
            self.t.schedule_callback("when stock arrives", f"stock_shortfall_followup:{sku}:{q['requested'] - qty}")
        msgs = [self.say("noted", items=self.qty_phrase(sku, qty))] if ok else []
        return self.reply(*msgs, self._next())

    def _p_oos(self, text):
        q = self.pending
        if _has(text, YES_SOFT) and not nlu.is_no(text) and q.get("alt_sku"):
            fq, _ = nlu.free_quantity(text)
            qty = fq or q["alt_qty"]
            self.pending = None
            msgs = [self.say("noted", items=self.qty_phrase(q["alt_sku"], qty))] if self._set(q["alt_sku"], qty) else []
            return self.reply(*msgs, self._next())
        if nlu.is_no(text):
            self.pending = None
            if q.get("alt_sku"):
                self.declined.add(q["alt_sku"])
            return self.reply(self.say("xs_declined"), self._next())
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if ms:
            self.pending = None
            return self._apply_and_continue(ms, text)
        return None

    def _p_cross_sell(self, text):
        q = self.pending
        if self._is_correction(text) and (self._old_qty_target(text) or nlu.is_no(text)):
            msgs = self._apply_correction(text) or []
            return self.reply(*msgs, self._ask_cross_sell_again(q))
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        xs_mentioned = [m for m in ms if q["sku"] in m.candidates or (m.candidates and set(m.candidates) &
                        set(nlu.FAMILIES.get(self._family_of(q["sku"]), (0, []))[1]))]
        if ms and not (len(ms) == 1 and xs_mentioned and not xs_mentioned[0].negated and ms[0].sku in (None, q["sku"])):
            self.pending = None
            return self._apply_and_continue(ms, text)
        if _has(text, YES_SOFT) and not nlu.is_no(text):
            fq, unit = nlu.free_quantity(text)
            if xs_mentioned and xs_mentioned[0].qty:
                fq = xs_mentioned[0].qty
            if unit == "box":
                self.pending = None
                self.queue.insert(0, {"type": "clarify_unit", "sku": q["sku"], "n": fq})
                return self.reply(self._next())
            qty = fq or q["qty"]
            self.pending = None
            msgs = [self.say("noted", items=self.qty_phrase(q["sku"], qty))] if self._set(q["sku"], qty) else []
            return self.reply(*msgs, self._next())
        if xs_mentioned and xs_mentioned[0].qty:
            self.pending = None
            return self._apply_and_continue(ms, text)
        fq, unit = nlu.free_quantity(text)
        if fq is not None and not nlu.is_no(text):
            self.pending = None
            msgs = [self.say("noted", items=self.qty_phrase(q["sku"], fq))] if self._set(q["sku"], fq) else []
            return self.reply(*msgs, self._next())
        if nlu.is_no(text) or nlu.has_intent(text, "done"):
            self.pending = None
            self.declined.add(q["sku"])
            return self.reply(self.say("xs_declined"), self._next())
        return None

    def _reask(self) -> str:
        """Re-ask the open question in the CURRENT language (after a side question or a switch)."""
        q = self.pending
        if not q:
            return self._next()
        typ = q["type"]
        if typ == "suggest":
            sugg = self.join([self.qty_phrase(k, v) for k, v in q["items"].items()])
            return self.say("reask_suggest", sugg=sugg)
        if typ == "cross_sell":
            return self._ask_cross_sell_again(q)
        if typ == "confirm":
            return self._read_back()
        if typ in ("clarify_sku", "clarify_volume", "clarify_unit", "clarify_qty", "stock_limit", "oos"):
            return self._ask(q)
        if typ == "callback_offer":
            return self.say("not_interested", nn=self.nn())
        if typ == "complaint_continue":
            return self.say("complaint_reask")
        if typ == "verify":
            return self.say("who", store=self.s.plan["retailer_name"])
        if typ == "brand":
            return self.say("brand_more", brand=q["brands"][0]) if q.get("more") else self._brand_intro()
        return self.say("open")

    def _ask_suggest_again(self, items):
        self.pending = {"type": "suggest", "items": items, "more": True}
        sugg = self.join([self.qty_phrase(k, v) for k, v in items.items()])
        return self.say("suggest_again", sugg=sugg)

    def _ask_cross_sell_again(self, q):
        self.pending = q
        return self.say("cross_sell_again", item=self.qty_phrase(q["sku"], q["qty"]))

    def _family_of(self, sku):
        for f, (_, skus, _) in nlu.FAMILIES.items():
            if sku in skus and f != "parachute_advansed":
                return f
        return ""

    def _p_confirm(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        changed = bool(ms) or self._is_correction(text)
        if changed:
            self.pending = None
            msgs = self._apply(ms, text) if ms else (self._apply_correction(text) or [])
            if self.queue:
                return self.reply(*msgs, self._next())
            return self.reply(*msgs, self._read_back() if self.s.order.lines else self.say("open"))
        if nlu.is_yes(text) or _has(text, ["confirm", "place kar", "kar dijiye", "kar do", "haan", "yes"]) and not nlu.is_no(text):
            r = self.t.confirm_order(text)
            if r.get("ok"):
                self.t.end_call("order_placed")
                self.pending = None
                return self.reply(self.say("confirmed", nn=self.nn(), oid=r["order_id"]))
            if r.get("error") in ("exceeds_stock", "out_of_stock"):
                self._set(r["sku"], r.get("available") or 0)
                return self.reply(self._next())
            return self.reply(self._read_back())
        if nlu.is_no(text):
            self.pending = {"type": "change"}
            return self.reply(self.say("what_change"))
        return None

    def _p_change(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if ms or self._is_correction(text):
            self.pending = None
            msgs = self._apply(ms, text) if ms else (self._apply_correction(text) or [])
            if self.queue:
                return self.reply(*msgs, self._next())
            return self.reply(*msgs, self._read_back() if self.s.order.lines else self.say("open"))
        if _has(text, ["cancel", "kuch nahi chahiye", "rehne do", "order nahi"]):
            self.s.order.cancel()
            self.t.end_call("no_order")
            return self.reply(self.say("goodbye", nn=self.nn()))
        if nlu.is_yes(text) or nlu.has_intent(text, "done"):
            self.pending = None
            return self.reply(self._read_back())
        return None

    def _p_callback_offer(self, text):
        if nlu.is_no(text) and not re.search(r"\d", text):
            self.pending = None
            self.t.end_call("no_order")
            return self.reply(self.say("goodbye", nn=self.nn()))
        if _has(text, YES_SOFT) or nlu.has_intent(text, "busy") or re.search(r"\d", text) \
                or _has(text, ["kal", "tomorrow", "next week", "agle hafte", "monday", "somvar"]):
            parsed_text = text if (re.search(r"\d", text) or _has(text, ["kal", "tomorrow", "shaam", "subah", "evening", "morning"])) else "next week"
            r = self.t.schedule_callback(parsed_text, "retailer_declined_today_agreed_callback")
            self.pending = None
            self.t.end_call("callback")
            return self.reply(self.say("callback_ok", when=self._when(r), nn=self.nn()))
        return None

    def _p_complaint_continue(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if ms:
            self.pending = None
            return self._apply_and_continue(ms, text)
        if (_has(text, YES_SOFT) or _has(text, ["order le lo", "le lijiye", "le lo"])) and not nlu.is_no(text):
            self.pending = None
            return self.reply(self.say("continue_order"), self._pitch())
        if nlu.is_no(text) or _has(text, ["pehle", "first", "resolve", "baad mein"]):
            self.pending = None
            self.t.end_call("complaint")
            return self.reply(self.say("complaint_close"))
        return None

    def _p_verify(self, text):
        return self._verify(text)

    # ------------------------------------------------------------------ free form
    def _free(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if ms:
            self.pending = None
            return self._apply_and_continue(ms, text)
        if self._is_correction(text):
            msgs = self._apply_correction(text)
            if msgs is not None:
                return self.reply(*msgs, self._next())
        if nlu.has_intent(text, "done"):
            self.pending = None
            self.suggested = {}
            if self.s.order.lines:
                if not self.s.cross_sell_offered:
                    return self.reply(self._next())
                return self.reply(self._read_back())
            return self._not_interested(text)
        if nlu.has_intent(text, "repeat"):
            last = next((x["text"] for x in reversed(self.s.transcript) if x["role"] == "agent"), "")
            self.s.transcript.pop()  # don't double-log retailer line
            return self.reply(last)
        if nlu.is_no(text):
            if self.s.order.lines:
                return self.reply(self._read_back())
            return self._not_interested(text)
        if _has(text, YES_SOFT):
            if self.s.order.lines:
                return self.reply(self._next())
            return self.reply(self._pitch())
        return None

    def _unclear(self):
        self.unclear += 1
        if self.unclear >= rules.UNCLEAR_LIMIT:
            self.t.escalate_to_human("repeated_misunderstanding", "normal")
            self.t.end_call("escalated")
            return self.reply(self.say("unclear_escalate", window=self.s.plan["calling_window"]))
        return self.reply(self.say("unclear"))

    # ------------------------------------------------------------------ exceptions
    def _when(self, r):
        h, d = r.get("callback_hour"), r.get("callback_date")
        from core.data import SNAPSHOT_DATE
        import datetime as dt
        day = dt.date.fromisoformat(d)
        delta = (day - SNAPSHOT_DATE).days
        dkey = "today" if delta <= 0 else ("tomorrow" if delta == 1 else "next_week")
        period = self.G["period"]["m" if h < 12 else ("a" if h < 16 else "e")]
        hh = h if h <= 12 else h - 12
        out = self.G["when"].format(day=self.G["day"][dkey], period=period, h=hh,
                                    ampm="PM" if h >= 12 else "AM")
        return re.sub(r"\s{2,}", " ", out).strip()

    def _busy(self, text):
        r = self.t.schedule_callback(text, "retailer_busy")
        self.t.end_call("callback")
        return self.reply(self.say("busy", nn=self.nn(), when=self._when(r)))

    def _complaint(self, text):
        ms = nlu.parse_items(text, self.P())
        sku = None
        for m in ms:
            hist = [c for c in m.candidates if c in self.hist_skus()]
            if hist:
                sku = hist[0]
                break
            if m.sku:
                sku = m.sku
        r = self.t.log_complaint(text, sku)
        ctx = ""
        if r.get("record_context"):
            c = r["record_context"]
            ctx = self.say("complaint_ctx", name=self.name(sku), q=c["last_order_qty_on_record"],
                           unit=self.unit(sku, c["last_order_qty_on_record"])) + " "
        self.pending = {"type": "complaint_continue"}
        self.queue, self.suggested = [], {}
        return self.reply(self.say("complaint", nn=self.nn(), cid=r["complaint_id"], ctx=ctx))

    def _not_interested(self, text):
        if nlu.has_intent(text, "competitor") or _has(text, ["scheme", "offer", "promotion", "sasta", "cheaper"]):
            comp = next((c for c in nlu.INTENTS["competitor"] if re.search(rf"\b{re.escape(c)}\b", nlu.normalize(text))
                         and c not in ("competitor", "promotion", "scheme chal", "offer chal", "doosri company",
                                       "dusri company", "other company", "dusre brand", "doosre brand")), None)
            self.t.log_market_insight(f"Retailer said: {text}", comp.title() if comp else None)
            self.notes.append(self.say("insight_ack"))
        self.pending = {"type": "callback_offer"}
        self.queue, self.suggested = [], {}
        return self.reply(self.say("not_interested", nn=self.nn()))

    def _question(self, text):
        ms = nlu.parse_items(text, self.P(), focus_family=self.focus_family)
        if not ms:
            if self.focus_sku and nlu.has_intent(text, "price"):
                ms = [nlu.ItemMention(raw=text, sku=self.focus_sku, candidates=[self.focus_sku])]
            else:
                return None
        m = ms[0]
        if nlu.has_intent(text, "sizes") or (m.sku is None and len(m.candidates) > 1):
            fam = nlu.FAMILIES.get(m.family or "", (None, None, None))[2] or " / ".join(
                sorted({self.P()[c]["Brand"] for c in m.candidates}))
            parts = []
            for c in m.candidates:
                p = self.P()[c]
                st = self.s.store.stock(self.s.retailer["Distributor_ID"], c)
                tag = "" if st["available"] > 0 else self.say("oos_tag")
                label = p["Pack_Size"] if len({self.P()[x]["Product_Name"] for x in m.candidates}) == 1 else self.name(c)
                parts.append(f"{label} ₹{p['Distributor_Billing_Price_INR']}{tag}")
            self.focus_family = m.family or self.focus_family
            return self.say("sizes", family=fam, list=", ".join(parts))
        sku = m.sku
        self.focus_sku = sku
        self.q_focus = sku
        r = self.t.get_product_info(sku)
        st = (self.say("stock_no") if r["available_units"] <= 0 else
              self.say("stock_low", n=r["available_units"], unit=self.unit(sku, r["available_units"]))
              if r["available_units"] <= rules.LOW_STOCK_UNITS else self.say("stock_yes"))
        if nlu.has_intent(text, "price"):
            return self.say("price", name=self.name(sku), mrp=r["mrp_inr"], price=r["billing_price_inr"],
                            unit=self.unit(sku, 1), stock=st)
        return st
