"""Deterministic language understanding for retailer speech (English, Hindi, Hinglish).

Used in two ways:
  * by the rule-based agent as its full NLU, and
  * by BOTH agents as the validation layer (SKU resolution, quantity/unit checks),
    so an LLM can never put an ambiguous SKU or an unclear unit into an order.

Design rule: when something is ambiguous we return the ambiguity, never a guess.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import indic

# Session language hint (set by the agent per turn): picks the Indic lexicon for Devanagari
# (Hindi vs Marathi) and for romanised speech ("Tanglish").
CONTEXT = {"lang": "hi"}


def set_lang(code: str | None):
    CONTEXT["lang"] = code or "hi"

# ---------------------------------------------------------------- Devanagari
# Whole-word dictionary first (brands, units, yes/no), then a simple character
# transliteration for everything else, so Chrome's hi-IN speech output still works.
DEV_WORDS = {
    "पैराशूट": "parachute", "पेराशूट": "parachute", "सफोला": "saffola", "सफ़ोला": "saffola",
    "लिवॉन": "livon", "लिवोन": "livon", "लिवान": "livon", "सेट": "set", "वेट": "wet",
    "निहार": "nihar", "गोल्ड": "gold", "एक्टिव": "active", "ओट्स": "oats", "मसाला": "masala",
    "हनी": "honey", "शहद": "honey", "सीरम": "serum", "जेल": "gel", "डियो": "deo",
    "डिओडरेंट": "deodorant", "क्रीम": "cream", "पीनट": "peanut", "बटर": "butter",
    "जैस्मिन": "jasmine", "चमेली": "jasmine", "एलोवेरा": "aloe", "एलो": "aloe",
    "नारियल": "nariyal", "तेल": "tel", "लीटर": "litre", "लिटर": "litre", "एमएल": "ml",
    "मिली": "ml", "ग्राम": "g", "किलो": "kg", "पीस": "piece", "पिस": "piece",
    "डिब्बा": "dabba", "डिब्बे": "dabbe", "बॉक्स": "box", "बक्सा": "box", "पेटी": "peti",
    "कार्टन": "carton", "दर्जन": "darjan", "हाँ": "haan", "हां": "haan", "हा": "haan",
    "जी": "ji", "नहीं": "nahi", "नही": "nahi", "ना": "na", "ठीक": "theek", "है": "hai",
    "कन्फर्म": "confirm", "ओके": "ok", "बिल्कुल": "bilkul", "और": "aur", "के": "ke",
    "का": "ka", "की": "ki", "में": "mein", "बाद": "baad", "कल": "kal", "शाम": "shaam",
    "बजे": "baje", "बिजी": "busy", "व्यस्त": "busy", "शिकायत": "shikayat", "गलत": "galat",
    "ग़लत": "galat", "कम": "kam", "ज्यादा": "zyada", "ज़्यादा": "zyada", "छोटा": "chhota",
    "छोटी": "chhoti", "बड़ा": "bada", "बड़ी": "badi", "डिस्काउंट": "discount", "स्कीम": "scheme",
    "दाम": "daam", "रेट": "rate", "कितने": "kitne", "कितना": "kitna", "भेज": "bhej",
    "दीजिए": "dijiye", "दो": "do", "दे": "de", "बस": "bas", "इतना": "itna", "ही": "hi",
    "पिछली": "pichhli", "बार": "baar", "जितना": "jitna", "वही": "wahi",
    "एक": "ek", "तीन": "teen", "चार": "char", "पांच": "paanch", "पाँच": "paanch", "छह": "chhe",
    "सात": "saat", "आठ": "aath", "नौ": "nau", "दस": "das", "ग्यारह": "gyarah", "बारह": "barah",
    "तेरह": "terah", "चौदह": "chaudah", "पंद्रह": "pandrah", "सोलह": "solah", "सत्रह": "satrah",
    "अठारह": "atharah", "उन्नीस": "unnis", "बीस": "bees", "पच्चीस": "pachchis", "तीस": "tees",
    "चालीस": "chalis", "पचास": "pachas", "सौ": "sau", "आधा": "aadha",
    "इंग्लिश": "english", "अंग्रेजी": "english", "अंग्रेज़ी": "english", "हिंदी": "hindi", "हिन्दी": "hindi",
    "स्टॉक": "stock", "ऑर्डर": "order", "पैकेट": "packet", "बोतल": "bottle", "पेटी": "peti",
    "ऑफर": "offer", "रोबोट": "robot", "कौन": "kaun", "भेजिए": "bhejiye", "भेजो": "bhejo", "चाहिए": "chahiye",
    "करना": "karna", "करो": "karo", "कर": "kar", "मत": "mat", "दोबारा": "dobara", "फोन": "phone",
    "कॉल": "call", "बाद": "baad", "शिकायत": "shikayat", "बस": "bas", "आया": "aaya", "आए": "aaye",
    "सुबह": "subah", "अगले": "agle", "हफ्ते": "hafte", "हफ़्ते": "hafte",
}
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai",
      "ओ": "o", "औ": "au", "ऋ": "ri", "ऑ": "o"}
_M = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o",
      "ौ": "au", "ृ": "ri", "ॉ": "o", "ं": "n", "ँ": "n", "ः": "h", "्": ""}
_C = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
              ["k", "kh", "g", "gh", "n", "ch", "chh", "j", "jh", "n", "t", "th", "d", "dh", "n",
               "t", "th", "d", "dh", "n", "p", "ph", "b", "bh", "m", "y", "r", "l", "v", "sh",
               "sh", "s", "h"]))
_C.update({"क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "d", "ढ़": "dh", "फ़": "f"})
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _translit_word(w: str) -> str:
    if w in DEV_WORDS:
        return DEV_WORDS[w]
    out, i = [], 0
    while i < len(w):
        ch = w[i]
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if ch in _C:
            base = _C[ch]
            if nxt == "़":  # nukta
                i += 1
                nxt = w[i + 1] if i + 1 < len(w) else ""
            if nxt in _M:
                out.append(base + _M[nxt]); i += 2; continue
            # inherent schwa, dropped at word end
            out.append(base + ("" if i == len(w) - 1 else "a"))
        elif ch in _V:
            out.append(_V[ch])
        elif ch in _M:
            out.append(_M[ch])
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def transliterate(text: str) -> str:
    text = text.translate(_DIGITS)
    if not re.search(r"[ऀ-ॿ]", text):
        return text
    return re.sub(r"[ऀ-ॿ]+", lambda m: _translit_word(m.group(0)), text)


# ---------------------------------------------------------------- numbers
HINDI_NUM = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "chhah": 6, "chah": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8,
    "nau": 9, "das": 10, "dus": 10, "gyarah": 11, "gyaarah": 11, "barah": 12, "baarah": 12,
    "terah": 13, "chaudah": 14, "chodah": 14, "pandrah": 15, "pandra": 15, "solah": 16,
    "satrah": 17, "atharah": 18, "attharah": 18, "unnis": 19, "unees": 19, "bees": 20,
    "bis": 20, "ikkis": 21, "ikkees": 21, "bais": 22, "baais": 22, "teis": 23, "chaubis": 24,
    "chaubees": 24, "pachchis": 25, "pachees": 25, "pachis": 25, "chhabbis": 26,
    "sattais": 27, "atthais": 28, "untees": 29, "tees": 30, "tis": 30, "paintis": 35,
    "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50, "sau": 100,
}
EN_NUM = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100,
}
# Words that are also ordinary Hindi/English words: only numbers when next to a unit.
AMBIGUOUS_NUM = {"do", "ek", "one", "tin", "sat", "ath", "che", "tis", "bis", "chah"}

UNIT_WORDS = {"piece", "pieces", "pcs", "pc", "peace", "pis", "nag", "unit", "units", "packet",
              "packets", "pack", "packs", "bottle", "bottles", "botal", "sachet", "sachets",
              "pouch", "pouches", "jar", "jars", "can", "cans", "tin", "tins", "pack"}
BOX_WORDS = {"box", "boxes", "boxs", "dabba", "dabbe", "dibba", "dibbe", "carton", "cartons",
             "case", "cases", "peti", "petiyan", "peti", "crate", "crates", "outer", "outers",
             "bundle", "bundles"}
DOZEN_WORDS = {"dozen", "darjan", "dazan", "darzan"}
SIZE_UNITS = {"ml": ("ml", 1), "millilitre": ("ml", 1), "milliliter": ("ml", 1),
              "l": ("ml", 1000), "lt": ("ml", 1000), "ltr": ("ml", 1000), "litre": ("ml", 1000),
              "liter": ("ml", 1000), "litres": ("ml", 1000), "liters": ("ml", 1000),
              "g": ("g", 1), "gm": ("g", 1), "gms": ("g", 1), "gram": ("g", 1), "grams": ("g", 1),
              "kg": ("g", 1000), "kgs": ("g", 1000), "kilo": ("g", 1000)}
PRE_UNIT = {"ke", "ka", "ki", "sirf", "only", "bas", "kul", "total"}


def normalize(text: str) -> str:
    text, _ = indic.normalize_indic(text or "", CONTEXT.get("lang"))
    t = transliterate(text or "").lower()
    t = t.replace("₹", " rs ")
    t = re.sub(r"(\d)\s*(ml|ltr|lt|l|litre|liter|litres|liters|kg|kgs|gm|gms|g|gram|grams)\b",
               r"\1 \2", t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"[^\w\s\.]", " ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)
    t = t.replace("half litre", "500 ml").replace("aadha litre", "500 ml") \
         .replace("adha litre", "500 ml").replace("half liter", "500 ml")
    t = t.replace("set wet", "setwet").replace("peanut butter", "peanutbutter") \
         .replace("aloe vera", "aloe").replace("aloevera", "aloe").replace("hair cream", "haircream") \
         .replace("masala oats", "masalaoats").replace("half dozen", "6 piece") \
         .replace("aadha darjan", "6 piece").replace("adha darjan", "6 piece")
    return re.sub(r"\s+", " ", t).strip()


def words_to_digits(tokens: list[str]) -> list[str]:
    out = []
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        prv = tokens[i - 1] if i else ""
        val = HINDI_NUM.get(tok, EN_NUM.get(tok))
        if val is None:
            out.append(tok); continue
        near_unit = nxt in UNIT_WORDS | BOX_WORDS | DOZEN_WORDS | set(SIZE_UNITS) or prv in PRE_UNIT
        if tok in AMBIGUOUS_NUM and not near_unit:
            out.append(tok); continue
        # english compounds: "twenty five"
        if out and out[-1].isdigit() and int(out[-1]) in (20, 30, 40, 50, 60) and val < 10 \
                and tokens[i - 1] in EN_NUM:
            out[-1] = str(int(out[-1]) + val); continue
        out.append(str(val))
    return out


# ---------------------------------------------------------------- catalog
FAMILIES = {
    # family: (brand, member SKUs, display name)
    "parachute_coco": ("parachute", ["P001", "P002", "P003"], "Parachute Coconut Oil"),
    "parachute_jasmine": ("parachute", ["P004"], "Parachute Advansed Jasmine"),
    "parachute_aloe": ("parachute", ["P005"], "Parachute Advansed Aloe Vera"),
    "parachute_advansed": ("parachute", ["P004", "P005"], "Parachute Advansed"),
    "parachute_cream": ("parachute", ["P016"], "Parachute Hair Cream"),
    "saffola_gold": ("saffola", ["P006", "P007"], "Saffola Gold"),
    "saffola_active": ("saffola", ["P008"], "Saffola Active"),
    "saffola_oats": ("saffola", ["P009", "P010"], "Saffola Oats"),
    "saffola_masala_oats": ("saffola", ["P011"], "Saffola Masala Oats"),
    "saffola_honey": ("saffola", ["P019"], "Saffola Honey"),
    "saffola_pb": ("saffola", ["P020"], "Saffola Peanut Butter"),
    "livon_serum": ("livon", ["P012", "P013"], "Livon Serum"),
    "setwet_gel": ("setwet", ["P014"], "Set Wet Hair Gel"),
    "setwet_deo": ("setwet", ["P015"], "Set Wet Deodorant"),
    "nihar_coco": ("nihar", ["P017", "P018"], "Nihar Naturals Coconut Oil"),
}
# keyword -> family (checked longest first, brand context resolves generic words)
FAMILY_KEYWORDS = [
    ("masalaoats", "saffola_masala_oats"), ("peanutbutter", "saffola_pb"),
    ("haircream", "parachute_cream"), ("jasmine", "parachute_jasmine"),
    ("chameli", "parachute_jasmine"), ("aloe", "parachute_aloe"),
    ("advansed", "parachute_advansed"), ("advanced", "parachute_advansed"),
    ("gold", "saffola_gold"), ("active", "saffola_active"), ("oats", "saffola_oats"),
    ("honey", "saffola_honey"), ("shahad", "saffola_honey"), ("peanut", "saffola_pb"),
    ("serum", "livon_serum"), ("gel", "setwet_gel"), ("deodorant", "setwet_deo"),
    ("deo", "setwet_deo"), ("spray", "setwet_deo"), ("cream", "parachute_cream"),
]
BRANDS = {"parachute": "parachute", "parashoot": "parachute", "parachut": "parachute",
          "pairashut": "parachute", "saffola": "saffola", "safola": "saffola", "saffolla": "saffola",
          "livon": "livon", "liwon": "livon", "lavon": "livon", "setwet": "setwet",
          "nihar": "nihar", "nihaar": "nihar"}
BRAND_DEFAULT_FAMILY = {"parachute": "parachute_coco", "livon": "livon_serum", "nihar": "nihar_coco"}
BRAND_NAMES = {"parachute": "Parachute", "saffola": "Saffola", "livon": "Livon",
               "setwet": "Set Wet", "nihar": "Nihar"}
SMALL_WORDS = {"chhota", "chota", "chhoti", "choti", "small", "chhote", "chote", "smaller"}
BIG_WORDS = {"bada", "badi", "bade", "big", "large", "bigger", "bara"}


def size_of(product: dict) -> tuple[str, float]:
    m = re.match(r"([\d\.]+)\s*(\w+)", product["Pack_Size"].lower())
    unit, mult = SIZE_UNITS.get(m.group(2), ("x", 1))
    return unit, float(m.group(1)) * mult


@dataclass
class ItemMention:
    raw: str
    family: str | None = None
    brand: str | None = None
    candidates: list[str] = field(default_factory=list)  # SKU ids still possible
    sku: str | None = None                               # resolved SKU
    qty: int | None = None                               # quantity in selling units
    unit_issue: str | None = None                        # 'box' | 'volume' | None
    volume: float | None = None                          # total ml/g when said "10 litre"
    relative: str | None = None                          # 'same' | 'vague' | 'more_n'
    negated: bool = False
    size_hint: str | None = None                         # 'small' | 'big'
    size_given: bool = False

    @property
    def ambiguous(self) -> bool:
        return self.sku is None and len(self.candidates) > 1


SPLIT_RE = re.compile(r"\b(?:aur|and|plus|also|bhi|tatha|phir|then)\b|,|;|\+|&")
NEG_WORDS = {"nahi", "nahin", "nai", "mat", "no", "skip", "dont", "don", "not", "remove",
             "hata", "hatao", "hatado", "cancel", "na", "rehne", "without"}
SAME_PHRASES = ["same as last", "pichhli baar jitna", "pichli baar jitna", "pichhli baar wala",
                "pehle jitna", "pahle jitna", "wahi quantity", "same quantity", "utna hi", "utne hi",
                "same as before", "last time jitna", "last time wala", "same last time",
                "previous quantity", "same as previous", "jitna pichhli baar", "jitna pichli baar"]
VAGUE_PHRASES = ["few more", "a few", "thoda zyada", "thoda jyada", "kuch zyada", "kuch jyada",
                 "zyada than last", "more than last", "thoda aur", "thode zyada", "thode jyada",
                 "zyada bhej", "jyada bhej", "thoda kam", "kuch kam", "less than last", "some more",
                 "pichhli baar se zyada", "pichli baar se zyada", "pichhli baar se jyada",
                 "pichli baar se jyada", "jyada", "zyada", "kam se kam", "thoda sa", "kuch"]


def _find_sizes(tokens):
    """Return list of (index_start, index_end, unit, value) for 'number unit' spans."""
    spans = []
    for i in range(len(tokens) - 1):
        if re.fullmatch(r"\d+(\.\d+)?", tokens[i]) and tokens[i + 1] in SIZE_UNITS:
            unit, mult = SIZE_UNITS[tokens[i + 1]]
            spans.append((i, i + 1, unit, float(tokens[i]) * mult))
    return spans


def parse_segment(seg: str, products: dict, inherit_family: str | None = None) -> ItemMention:
    tokens = words_to_digits(seg.split())
    text = " ".join(tokens)
    m = ItemMention(raw=seg)

    # --- brand / family
    brand = next((BRANDS[t] for t in tokens if t in BRANDS), None)
    fam = None
    for kw, f in FAMILY_KEYWORDS:
        if kw in tokens:
            fb = FAMILIES[f][0]
            if brand and fb != brand:
                continue  # e.g. "gold" with brand parachute -> ignore
            fam = f
            break
    if not fam and brand:
        fam = BRAND_DEFAULT_FAMILY.get(brand)
        if fam is None:  # Saffola / Set Wet alone: ambiguous across families
            m.brand = brand
            m.candidates = [s for f, (b, skus, _) in FAMILIES.items() if b == brand
                            and f != "parachute_advansed" for s in skus]
    if not fam and not brand and ("coconut" in tokens or "nariyal" in tokens):
        m.candidates = ["P001", "P002", "P003", "P017", "P018"]
    if not fam and not m.candidates and inherit_family:
        fam = inherit_family
    if fam:
        m.family, m.brand = fam, FAMILIES[fam][0]
        m.candidates = list(FAMILIES[fam][1])

    # --- sizes vs volume quantities
    sizes = _find_sizes(tokens)
    used = set()
    valid_sizes = {sku: size_of(products[sku]) for sku in m.candidates} if m.candidates else {}
    for (a, b, unit, val) in sizes:
        matching = [s for s, (u, v) in valid_sizes.items() if u == unit and abs(v - val) < 1e-6]
        if matching:
            m.candidates, m.size_given = matching, True
            used.update({a, b})
        elif valid_sizes and any(u == unit for u, _ in valid_sizes.values()):
            # e.g. "10 litre" of Saffola Gold -> a total volume, not a pack size
            m.volume, m.unit_issue = val, "volume"
            used.update({a, b})
        elif not m.candidates:
            # size without any product context; keep for inheritance (e.g. "200 ml ke 10")
            m.size_given = True
            used.update({a, b})
            m._loose_size = (unit, val)  # type: ignore[attr-defined]

    if any(t in SMALL_WORDS for t in tokens):
        m.size_hint = "small"
    elif any(t in BIG_WORDS for t in tokens):
        m.size_hint = "big"

    # --- quantity
    rest = [(i, t) for i, t in enumerate(tokens) if i not in used]
    nums = [(i, t) for i, t in rest if re.fullmatch(r"\d+", t)]
    qty = None
    unit_after = None
    for i, t in nums:
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if nxt in UNIT_WORDS | BOX_WORDS | DOZEN_WORDS:
            qty, unit_after = int(t), nxt
    if qty is None and nums:
        qty = int(nums[-1][1])  # "10 nahi 15" -> 15 ; "500 ml ke 15" -> 15
        nxt_i = nums[-1][0] + 1
        unit_after = tokens[nxt_i] if nxt_i < len(tokens) else None
    if qty is None and any(t in DOZEN_WORDS for t in tokens):
        qty, unit_after = 1, "dozen"
    if unit_after in DOZEN_WORDS:
        qty = (qty or 1) * 12
    elif unit_after in BOX_WORDS or (qty is not None and any(t in BOX_WORDS for t in tokens)):
        m.unit_issue = "box"
    if qty is not None and m.unit_issue != "volume":
        m.qty = qty
    if qty is None and m.unit_issue != "volume" and any(t in BOX_WORDS for t in tokens):
        m.unit_issue = "box"

    # more / same / vague
    if qty is not None and any(t in ("more", "zyada", "jyada", "extra", "add") for t in tokens) \
            and not any(t in ("kar", "karo", "make") for t in tokens):
        m.relative = "more_n"
    elif any(p in text for p in SAME_PHRASES):
        m.relative = "same"
    elif qty is None and "stock" not in tokens and "stok" not in tokens \
            and any(re.search(rf"\b{re.escape(p)}\b", text) for p in VAGUE_PHRASES):
        m.relative = "vague"

    # negation only when no number (a number after 'nahi' is a correction: "10 nahi 15")
    if qty is None and m.unit_issue is None and any(t in NEG_WORDS for t in tokens):
        m.negated = True

    if len(m.candidates) == 1:
        m.sku = m.candidates[0]
    return m


def parse_items(text: str, products: dict, focus_family: str | None = None) -> list[ItemMention]:
    """Split an utterance into item mentions, carrying product context across segments.

    "Parachute 500 ml ke 15 aur 200 ml ke 10" -> two mentions, both Parachute Coconut Oil.
    """
    norm = normalize(text)
    segs = [s.strip() for s in SPLIT_RE.split(norm) if s and s.strip()]
    out, utt_family = [], None
    for seg in segs:
        m = parse_segment(seg, products, inherit_family=None)
        loose = getattr(m, "_loose_size", None)
        # Inherit product context: from an earlier segment of THIS utterance when the segment
        # carries a quantity/size ("...ke 15 aur 200 ml ke 10"), or from the previous turn's
        # focus only when a pack size is spoken ("200 ml wala"). Bare "nahi"/"15 kar do" never inherit.
        inherit = None
        if not m.candidates:
            if utt_family and (m.size_given or m.qty is not None or m.relative or m.negated or m.unit_issue):
                inherit = utt_family
            elif focus_family and loose:
                inherit = focus_family
        if inherit:
            m2 = parse_segment(seg, products, inherit_family=inherit)
            if loose and m2.candidates:
                unit, val = loose
                match = [s for s in m2.candidates if size_of(products[s]) == (unit, val)]
                if match:
                    m2.candidates, m2.size_given = match, True
                    m2.sku = match[0] if len(match) == 1 else None
                elif FAMILIES[inherit][0]:
                    # size not in the inherited family (e.g. 200 ml of a 500 ml-only family)
                    m2.candidates, m2.sku = [], None
            m = m2
        if m.family:
            utt_family = m.family
        if m.candidates or m.family:
            out.append(m)
    return out


def mentions_product(text: str, products: dict) -> bool:
    return any(m.candidates for m in parse_items(text, products))


def free_quantity(text: str) -> tuple[int | None, str | None]:
    """A bare quantity with no product: 'haan 15 kar do' -> (15, None); '2 box' -> (2,'box')."""
    tokens = words_to_digits(normalize(text).split())
    nums = [(i, t) for i, t in enumerate(tokens) if re.fullmatch(r"\d+", t)
            and not (i + 1 < len(tokens) and tokens[i + 1] in SIZE_UNITS)]
    if not nums:
        if any(t in DOZEN_WORDS for t in tokens):
            return 12, None
        return None, None
    i, t = nums[-1]
    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
    q = int(t)
    if nxt in DOZEN_WORDS:
        return q * 12, None
    if nxt in BOX_WORDS or any(w in BOX_WORDS for w in tokens):
        return q, "box"
    return q, None


# ---------------------------------------------------------------- intents
def _has(text: str, phrases) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text) for p in phrases)


YES = ["haan", "han", "haa", "ha", "haanji", "haan ji", "ji haan", "ji", "yes", "yeah", "yep", "ok",
       "okay", "theek hai", "thik hai", "theek", "thik", "sure", "confirm", "confirmed", "kar do",
       "kar dijiye", "kardo", "place kar do", "bilkul", "chalega", "done", "go ahead", "please do",
       "correct", "sahi hai", "right", "perfect", "bhej do", "bhej dijiye", "de do", "de dijiye",
       "haan bhejo", "jaroor", "zaroor", "of course", "fine", "alright", "bataiye", "boliye", "bolo",
       "speaking", "haan boliye", "haan bataiye", "yes speaking", "ha bolo", "hanji", "hello"]
NO = ["nahi", "nahin", "nai", "no", "nope", "mat", "na", "not now", "rehne do", "rehne dijiye",
      "cancel", "nahi chahiye", "don't", "dont", "not needed", "no thanks", "no thank you"]
INTENTS = {
    "dnc": ["do not call", "don't call", "dont call", "never call", "stop calling", "call mat karna",
            "call mat karo", "phone mat karna", "phone mat karo", "dobara call mat", "dubara call mat",
            "call na kare", "call na karein", "call nahi karna", "remove my number",
            "call band karo", "mat karna call", "phir se call mat", "wapas call mat"],
    "human": ["human", "insaan", "insan", "real person", "sales rep", "sales representative",
              "representative", "salesman", "sales man", "agent se baat", "manager", "asli aadmi",
              "aadmi se baat", "person se baat", "speak to someone", "talk to someone", "speak to a person",
              "talk to a person", "executive", "officer se", "kisi se baat", "rep se baat"],
    "complaint": ["complaint", "shikayat", "galat", "wrong quantity", "wrong product", "wrong order",
                  "kam aaya", "kam aya", "kam aaye", "kam aayi", "short aaya", "short supply",
                  "damaged", "toota", "tuta", "leak", "expired", "expiry", "kharab", "missing",
                  "nahi aaya", "nahi aya", "incorrect", "less quantity", "short delivery",
                  "zyada aaya", "jyada aaya", "delivery nahi", "not delivered", "problem tha",
                  "issue tha", "galti"],
    "discount": ["discount", "chhoot", "chhut", "chut", "scheme do", "scheme dijiye", "koi scheme",
                 "scheme hai kya", "any scheme", "any offer", "offer hai kya", "koi offer", "offer do", "kam karo", "rate kam",
                 "daam kam", "margin badha", "extra margin", "better rate", "best price", "kuch kam",
                 "concession", "deal do", "free goods", "free dena"],
    "busy": ["busy", "baad mein", "baad me", "bad me", "later", "call back", "callback", "call karo baad",
             "abhi time nahi", "time nahi", "free nahi", "customer hai", "grahak hai", "dukaan pe bheed",
             "baje ke baad", "baje call", "shaam ko", "kal call", "tomorrow", "kal karna", "after",
             "phir call", "dobara call karo", "dubara call karo", "thodi der", "thodi der mein",
             "evening", "call me at", "call at", "next week", "agle hafte", "agle week", "call karna",
             "call kar lena", "call kijiye", "call kar dena", "phone karna", "baad me call", "kal karna"],
    "not_interested": ["nahi chahiye", "not interested", "interest nahi", "kuch nahi chahiye",
                       "order nahi", "abhi order nahi", "no order", "stock full", "stock bhara",
                       "stock hai abhi", "maal hai", "maal pada", "stocked up", "enough stock",
                       "already have", "zarurat nahi", "jarurat nahi", "need nahi", "nothing today",
                       "kuch nahi", "nahi lena", "nahi dena", "don't need", "dont need", "abhi nahi chahiye"],
    "wrong_party": ["wrong number", "galat number", "rong number", "yeh nahi hai", "ye nahi hai",
                    "not this", "no such", "aisa koi", "nahi hai yahan", "koi nahi hai", "this is not",
                    "i am not", "main nahi hoon", "wo nahi hai", "woh nahi hai", "owner nahi",
                    "malik nahi", "seth nahi", "not available", "bahar gaye", "nahi hain abhi"],
    "price": ["price", "rate", "kitne ka", "kitne ki", "kitna ka", "kitne mein", "daam", "dam kya",
              "mrp", "cost", "kitne rupaye", "kitne rupees", "how much is", "how much does",
              "billing", "kya rate", "rate kya", "kya bhav", "bhav"],
    "sizes": ["size", "sizes", "pack size", "kaun se size", "konsa size", "kaunsa size", "kitne ml",
              "which pack", "what packs", "kaun kaun", "variant", "options"],
    "stock_q": ["stock hai kya", "available hai", "milega", "mil jayega", "in stock", "available",
                "stock mein hai", "hai kya"],
    "done": ["bas", "bas itna", "itna hi", "that's all", "thats all", "that is all", "nothing else",
             "aur kuch nahi", "kuch aur nahi", "bas yahi", "that's it", "thats it", "done", "finish",
             "enough", "itna kaafi", "only this", "bas itna hi", "nothing more", "no more"],
    "repeat": ["repeat", "dobara bolo", "phir se bolo", "samajh nahi", "samjha nahi", "sorry what",
               "pardon", "kya bola", "kya kaha", "say again", "dobara boliye", "phir se boliye"],
    "competitor": ["dabur", "bajaj", "emami", "fortune", "dhara", "patanjali", "clinic plus", "vvd",
                   "kesh king", "navratna", "competitor", "doosri company", "dusri company",
                   "other company", "dusre brand", "doosre brand", "hul", "hindustan unilever",
                   "kpl", "shudh", "indulekha", "gemini", "sundrop", "nature fresh", "quaker", "kellogg",
                   "promotion", "scheme chal", "offer chal"],
    "what_is": ["kaun bol", "kaun hai", "who is this", "kaun", "kon bol", "who are you", "kahan se", "where are you calling",
                "kya chahiye", "kis liye", "why are you calling", "kisliye", "kis baare"],
    "is_ai": ["robot", "machine", "are you ai", "ai ho", "computer", "recorded", "bot ho", "real hai"],
}


def has_intent(text: str, name: str) -> bool:
    t = normalize(text)
    if name == "not_interested" and _has(t, ["stock hai", "stock full", "full hai"]) and "hai kya" not in t:
        return True
    return _has(t, INTENTS[name])


def is_yes(text: str) -> bool:
    t = normalize(text)
    if _has(t, ["nahi", "nahin", "no", "mat", "nope", "not", "dont", "cancel", "rehne"]):
        # "haan nahi" style contradictions -> not a clean yes
        return False
    return _has(t, YES)


def is_no(text: str) -> bool:
    return _has(normalize(text), NO)


EN_MARKERS = {"i", "the", "please", "send", "want", "need", "can", "you", "is", "it", "yes", "what",
              "how", "much", "my", "me", "we", "will", "would", "order", "give", "make", "of", "for",
              "and", "this", "that", "okay", "thanks", "thank", "sorry", "speak", "english", "pieces",
              "should", "let", "are", "do", "don't", "have", "has", "not", "be", "to", "there", "your",
              "last", "time", "all", "right", "fine", "good", "sure", "with", "also", "only", "some"}
HI_MARKERS = {"hai", "haan", "nahi", "kar", "karo", "kardo", "de", "dijiye", "do", "ke", "ka", "ki",
              "kya", "bhej", "bhejo", "chahiye", "aur", "ji", "mein", "me", "bhai", "bhaiya", "theek",
              "thik", "accha", "achha", "acha", "kitna", "kitne", "baad", "abhi", "bas", "hoon",
              "hain", "tha", "thi", "wala", "wali", "lena", "dena", "boliye", "bataiye", "baar",
              "pichhli", "pichli", "kal", "aaj", "sab", "koi", "kuch", "mujhe", "humein", "hume",
              "apna", "aap", "aapka", "nahin", "haanji", "bilkul", "zyada", "jyada", "rakh", "lijiye",
              "dukaan", "maal", "rupaye", "sirf", "yeh", "ye", "woh", "wo", "hindi", "kijiye", "karna"}


def detect_lang(text: str) -> str | None:
    """'en' / 'hi' / None. Devanagari -> hi. Roman text scored by marker words."""
    if re.search(r"[ऀ-ॿ]", text or ""):
        return "hi"
    toks = re.findall(r"[a-z']+", (text or "").lower())
    if "english" in toks and any(t in toks for t in ("speak", "talk", "in", "mein", "me")):
        return "en"
    if "hindi" in toks and any(t in toks for t in ("speak", "talk", "in", "mein", "me", "bolo")):
        return "hi"
    en = sum(t in EN_MARKERS for t in toks)
    hi = sum(t in HI_MARKERS for t in toks)
    if en >= 2 and en > hi * 1.5:
        return "en"
    if hi >= 1 and hi >= en:
        return "hi"
    return None


def parse_callback_time(text: str) -> dict:
    """Extract a requested callback time: {'text':..., 'hour': 17, 'day': 'today'|'tomorrow'}."""
    t = normalize(text)
    day = "tomorrow" if _has(t, ["kal", "tomorrow", "next day"]) else "today"
    if _has(t, ["next week", "agle hafte", "agle week"]):
        day = "next_week"
    hour = None
    mm = re.search(r"\b(\d{1,2})(?:[:\.](\d{2}))?\s*(?:baje|pm|p m|am|a m|o clock|oclock)?", t)
    if mm and _has(t, ["baje", "pm", "am", "after", "baad", "at", "ke baad", "tak", "o clock", "oclock"]):
        h = int(mm.group(1))
        is_am = re.search(rf"\b{h}(?:[:\.]\d{{2}})?\s*(am|a m)\b", t) or _has(t, ["subah", "morning"])
        if not is_am and 1 <= h <= 8:
            h += 12  # shop-hours heuristic: "5 baje" means 5 PM
        hour = h if 0 <= h <= 23 else None
    elif _has(t, ["shaam", "evening"]):
        hour = 17
    elif _has(t, ["dopahar", "afternoon", "lunch"]):
        hour = 14
    elif _has(t, ["subah", "morning"]):
        hour = 10
    return {"text": text.strip(), "hour": hour, "day": day}
