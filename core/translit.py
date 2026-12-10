"""Write English words (brands, store names, trade words) in the call's own script before speech.

Indian-language neural voices (Microsoft edge-tts, gTTS) often skip or garble Latin words inside, say,
Tamil text: "Marico-வோட AI sales assistant" comes out without "Marico". Spelling them in the native
script ("மாரிகோ") makes every voice say them. Known words use a hand-made lexicon; other words use
simple English pronunciation rules (only for non-Devanagari languages, whose voices skip Latin words).
"""
from __future__ import annotations

import re

from . import indic

# Devanagari spellings, as Indian shopkeepers say the words. Converted to the other scripts below.
DEVA = {
    # brands / products
    "marico": "मैरिको", "parachute": "पैराशूट", "saffola": "सफोला", "nihar": "निहार", "livon": "लिवॉन",
    "set": "सेट", "wet": "वेट", "naturals": "नैचुरल्स", "coconut": "कोकोनट", "oil": "ऑयल", "gold": "गोल्ड",
    "hair": "हेयर", "active": "एक्टिव", "advansed": "एडवांस्ड", "advanced": "एडवांस्ड", "aloe": "एलो",
    "vera": "वेरा", "jasmine": "जैस्मिन", "serum": "सीरम", "gel": "जेल", "cream": "क्रीम",
    "deodorant": "डियोडरेंट", "honey": "हनी", "oats": "ओट्स", "masala": "मसाला", "peanut": "पीनट",
    "butter": "बटर", "care": "केयर",
    # store-name words
    "friends": "फ्रेंड्स", "traders": "ट्रेडर्स", "trader": "ट्रेडर", "stores": "स्टोर्स", "store": "स्टोर",
    "super": "सुपर", "market": "मार्केट", "mart": "मार्ट", "general": "जनरल", "provisions": "प्रोविज़न्स",
    "provision": "प्रोविज़न", "agency": "एजेंसी", "agencies": "एजेंसीज़", "enterprises": "एंटरप्राइज़ेज़",
    "kirana": "किराना", "daily": "डेली", "needs": "नीड्स", "new": "न्यू", "modern": "मॉडर्न",
    "national": "नेशनल", "royal": "रॉयल", "city": "सिटी", "sri": "श्री", "shri": "श्री", "sai": "साई",
    "om": "ओम", "ganesh": "गणेश", "balaji": "बालाजी", "lakshmi": "लक्ष्मी", "mahalaxmi": "महालक्ष्मी",
    "krishna": "कृष्णा", "anand": "आनंद", "bharat": "भारत", "gupta": "गुप्ता", "kumar": "कुमार",
    "sharma": "शर्मा", "patel": "पटेल", "mohammed": "मोहम्मद", "a": "ए",
    # call / trade words
    "ai": "एआई", "sales": "सेल्स", "assistant": "असिस्टेंट", "order": "ऑर्डर", "orders": "ऑर्डर्स",
    "stock": "स्टॉक", "ml": "एमएल", "kg": "केजी", "g": "ग्राम", "gm": "ग्राम", "litre": "लीटर",
    "liter": "लीटर", "l": "लीटर", "pack": "पैक", "packs": "पैक्स", "piece": "पीस", "pieces": "पीस",
    "pcs": "पीस", "sachet": "सैशे", "box": "बॉक्स", "ok": "ओके", "okay": "ओके", "mrp": "एमआरपी",
    "total": "टोटल", "brand": "ब्रांड", "delivery": "डिलीवरी", "distributor": "डिस्ट्रीब्यूटर",
    "number": "नंबर", "sir": "सर", "madam": "मैडम", "thank": "थैंक", "thanks": "थैंक्स", "you": "यू",
    "yes": "यस", "no": "नो", "bottle": "बॉटल", "offer": "ऑफर", "price": "प्राइस", "rate": "रेट",
    "id": "आईडी", "sms": "एसएमएस", "whatsapp": "व्हाट्सऐप", "call": "कॉल", "hello": "हेलो",
    "your": "योर", "invoice": "इनवॉइस", "bill": "बिल", "payment": "पेमेंट", "cash": "कैश", "credit": "क्रेडिट",
    "discount": "डिस्काउंट", "scheme": "स्कीम", "free": "फ्री", "return": "रिटर्न", "damage": "डैमेज",
    "complaint": "कंप्लेंट", "product": "प्रोडक्ट", "products": "प्रोडक्ट्स", "sample": "सैंपल",
    "launch": "लॉन्च", "quantity": "क्वांटिटी", "extra": "एक्स्ट्रा", "today": "टुडे", "tomorrow": "टुमॉरो",
    "week": "वीक", "month": "मंथ", "customer": "कस्टमर", "customers": "कस्टमर्स", "breakfast": "ब्रेकफास्ट",
    "combo": "कॉम्बो", "time": "टाइम", "please": "प्लीज़", "sorry": "सॉरी", "same": "सेम", "again": "अगेन",
    "minimum": "मिनिमम", "small": "स्मॉल", "big": "बिग", "large": "लार्ज", "refill": "रिफिल", "jar": "जार",
    "pouch": "पाउच", "dozen": "डज़न", "carton": "कार्टन", "confirm": "कन्फर्म", "confirmed": "कन्फर्म्ड",
    "representative": "रिप्रेज़ेंटेटिव", "team": "टीम", "manager": "मैनेजर", "shop": "शॉप", "owner": "ओनर",
}

# Tamil has no voiced/aspirated letters, so common words get their usual Tamil spelling.
TAMIL = {
    "marico": "மாரிகோ", "parachute": "பாராசூட்", "saffola": "சஃபோலா", "nihar": "நிஹார்", "livon": "லிவான்",
    "set": "செட்", "wet": "வெட்", "naturals": "நேச்சுரல்ஸ்", "coconut": "கோகனட்", "oil": "ஆயில்",
    "gold": "கோல்ட்", "hair": "ஹேர்", "active": "ஆக்டிவ்", "advansed": "அட்வான்ஸ்டு", "advanced": "அட்வான்ஸ்டு",
    "aloe": "அலோ", "vera": "வேரா", "jasmine": "ஜாஸ்மின்", "serum": "சீரம்", "gel": "ஜெல்", "cream": "கிரீம்",
    "deodorant": "டியோடரண்ட்", "honey": "ஹனி", "oats": "ஓட்ஸ்", "masala": "மசாலா", "peanut": "பீனட்",
    "butter": "பட்டர்", "care": "கேர்",
    "friends": "ஃப்ரெண்ட்ஸ்", "traders": "டிரேடர்ஸ்", "trader": "டிரேடர்", "stores": "ஸ்டோர்ஸ்",
    "store": "ஸ்டோர்", "super": "சூப்பர்", "market": "மார்க்கெட்", "mart": "மார்ட்", "general": "ஜெனரல்",
    "provisions": "புரொவிஷன்ஸ்", "provision": "புரொவிஷன்", "agency": "ஏஜென்சி", "agencies": "ஏஜென்சீஸ்",
    "enterprises": "என்டர்பிரைசஸ்", "kirana": "கிரானா", "daily": "டெய்லி", "needs": "நீட்ஸ்", "new": "நியூ",
    "modern": "மாடர்ன்", "national": "நேஷனல்", "royal": "ராயல்", "city": "சிட்டி", "sri": "ஸ்ரீ",
    "shri": "ஸ்ரீ", "sai": "சாய்", "om": "ஓம்", "ganesh": "கணேஷ்", "balaji": "பாலாஜி", "lakshmi": "லட்சுமி",
    "mahalaxmi": "மகாலட்சுமி", "krishna": "கிருஷ்ணா", "anand": "ஆனந்த்", "bharat": "பாரத்",
    "gupta": "குப்தா", "kumar": "குமார்", "sharma": "சர்மா", "patel": "படேல்", "mohammed": "முகமது", "a": "ஏ",
    "ai": "ஏஐ", "sales": "சேல்ஸ்", "assistant": "அசிஸ்டென்ட்", "order": "ஆர்டர்", "orders": "ஆர்டர்கள்",
    "stock": "ஸ்டாக்", "ml": "எம்எல்", "kg": "கேஜி", "g": "கிராம்", "gm": "கிராம்", "litre": "லிட்டர்",
    "liter": "லிட்டர்", "l": "லிட்டர்", "pack": "பேக்", "packs": "பேக்குகள்", "piece": "பீஸ்",
    "pieces": "பீஸ்", "pcs": "பீஸ்", "sachet": "சாஷே", "box": "பாக்ஸ்", "ok": "ஓகே", "okay": "ஓகே",
    "mrp": "எம்ஆர்பி", "total": "டோட்டல்", "brand": "பிராண்ட்", "delivery": "டெலிவரி",
    "distributor": "டிஸ்ட்ரிபியூட்டர்", "number": "நம்பர்", "sir": "சார்", "madam": "மேடம்",
    "thank": "தேங்க்", "thanks": "தேங்க்ஸ்", "you": "யூ", "yes": "எஸ்", "no": "நோ", "bottle": "பாட்டில்",
    "offer": "ஆஃபர்", "price": "பிரைஸ்", "rate": "ரேட்", "id": "ஐடி", "sms": "எஸ்எம்எஸ்",
    "whatsapp": "வாட்ஸ்அப்", "call": "கால்", "hello": "ஹலோ",
    "your": "யுவர்", "invoice": "இன்வாய்ஸ்", "bill": "பில்", "payment": "பேமென்ட்", "cash": "கேஷ்",
    "credit": "கிரெடிட்", "discount": "டிஸ்கவுண்ட்", "scheme": "ஸ்கீம்", "free": "ஃப்ரீ", "return": "ரிட்டர்ன்",
    "damage": "டேமேஜ்", "complaint": "கம்ப்ளைன்ட்", "product": "புராடக்ட்", "products": "புராடக்ட்ஸ்",
    "sample": "சாம்பிள்", "launch": "லாஞ்ச்", "quantity": "குவான்டிட்டி", "extra": "எக்ஸ்ட்ரா",
    "today": "டுடே", "tomorrow": "டுமாரோ", "week": "வீக்", "month": "மந்த்", "customer": "கஸ்டமர்",
    "customers": "கஸ்டமர்ஸ்", "breakfast": "பிரேக்ஃபாஸ்ட்", "combo": "காம்போ", "time": "டைம்",
    "please": "ப்ளீஸ்", "sorry": "சாரி", "same": "சேம்", "again": "அகெய்ன்", "minimum": "மினிமம்",
    "small": "ஸ்மால்", "big": "பிக்", "large": "லார்ஜ்", "refill": "ரீஃபில்", "jar": "ஜார்", "pouch": "பவுச்",
    "dozen": "டஜன்", "carton": "கார்ட்டன்", "confirm": "கன்ஃபர்ம்", "confirmed": "கன்ஃபர்ம்டு",
    "representative": "ரெப்ரசென்டேட்டிவ்", "team": "டீம்", "manager": "மேனேஜர்", "shop": "ஷாப்", "owner": "ஓனர்",
}

# ------------------------------------------------------------ rough English -> Devanagari for unknown words
_CONS = [("sh", "श"), ("ch", "च"), ("th", "थ"), ("ph", "फ"), ("kh", "ख"), ("gh", "घ"), ("bh", "भ"),
         ("dh", "ध"), ("ck", "क"), ("qu", "क्व"), ("x", "क्स"), ("b", "ब"), ("d", "ड"), ("f", "फ"),
         ("g", "ग"), ("h", "ह"), ("j", "ज"), ("k", "क"), ("l", "ल"), ("m", "म"), ("n", "न"), ("p", "प"),
         ("q", "क"), ("r", "र"), ("s", "स"), ("t", "ट"), ("v", "व"), ("w", "व"), ("z", "ज़")]
_VOW = [("ee", "ई", "ी"), ("oo", "ऊ", "ू"), ("ea", "ई", "ी"), ("ai", "ए", "े"), ("ay", "ए", "े"),
        ("au", "ऑ", "ॉ"), ("aw", "ऑ", "ॉ"), ("ou", "आउ", "ाउ"), ("ow", "ओ", "ो"), ("oa", "ओ", "ो"),
        ("ie", "ई", "ी"), ("oi", "ॉइ", "ॉइ"), ("a", "अ", ""), ("e", "ए", "े"), ("i", "इ", "ि"), ("o", "ओ", "ो"), ("u", "अ", "")]


def _rough_deva(word: str) -> str:
    w = word.lower()
    if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":
        w = w[:-1]                                           # silent final e: "store" -> "stor"
    out, i, prev_cons = [], 0, False
    while i < len(w):
        if w[i] == "c":                                      # soft c before e/i/y
            tok, nxt = ("स", 1) if w[i + 1:i + 2] in ("e", "i", "y") else ("क", 1)
            out.append(("्" if prev_cons else "") + tok); prev_cons = True; i += nxt; continue
        if w[i] == "y":
            if i == 0:
                out.append("य"); prev_cons = True; i += 1; continue
            out.append("ी" if prev_cons else "ई"); prev_cons = False; i += 1; continue
        for k, v in _CONS:
            if w.startswith(k, i):
                out.append(("्" if prev_cons else "") + v); prev_cons = True; i += len(k); break
        else:
            for k, ind, mat in _VOW:
                if w.startswith(k, i):
                    if k == "a" and i == len(w) - 1:
                        ind, mat = "आ", "ा"                  # final a is long: "masala"
                    out.append(mat if prev_cons else ind); prev_cons = False; i += len(k); break
            else:
                i += 1
    return "".join(out)


# ------------------------------------------------------------ Devanagari -> target script
_TA_CONS = {"क": "க", "ख": "க", "ग": "க", "घ": "க", "ङ": "ங", "च": "ச", "छ": "ச", "ज": "ஜ", "झ": "ஜ",
            "ञ": "ஞ", "ट": "ட", "ठ": "ட", "ड": "ட", "ढ": "ட", "ण": "ண", "त": "த", "थ": "த", "द": "த",
            "ध": "த", "न": "ன", "प": "ப", "फ": "ஃப", "ब": "ப", "भ": "ப", "म": "ம", "य": "ய", "र": "ர",
            "ल": "ல", "व": "வ", "श": "ஷ", "ष": "ஷ", "स": "ஸ", "ह": "ஹ", "ळ": "ள"}
_TA_VOW = {"अ": "அ", "आ": "ஆ", "इ": "இ", "ई": "ஈ", "उ": "உ", "ऊ": "ஊ", "ए": "ஏ", "ऐ": "ஐ", "ओ": "ஓ",
           "औ": "ஔ", "ऑ": "ஆ", "ऍ": "ஏ"}
_TA_MAT = {"ा": "ா", "ि": "ி", "ी": "ீ", "ु": "ு", "ू": "ூ", "े": "ே", "ै": "ை", "ो": "ோ", "ौ": "ௌ",
           "ॉ": "ா", "ॅ": "ே", "्": "்", "ं": "ன்", "ृ": "ிரு"}
_MATRAS = set("ािीुूेैोौॉॅृ्ं")
_DRAVIDIAN = {"ta", "te", "kn", "ml"}   # a bare final consonant would be read with a vowel: add a virama


def _to_tamil(deva: str) -> str:
    out = []
    chars = list(deva.replace("़", ""))
    for j, ch in enumerate(chars):
        nxt = chars[j + 1] if j + 1 < len(chars) else ""
        if ch in _TA_CONS:
            c = _TA_CONS[ch]
            if ch == "न" and j == 0:
                c = "ந"                                       # word-initial na
            out.append(c + ("" if nxt in _MATRAS else ("்" if not nxt else "")))
        elif ch in _TA_VOW:
            out.append(_TA_VOW[ch])
        elif ch in _TA_MAT:
            out.append(_TA_MAT[ch])
        else:
            out.append(ch)
    return "".join(out)


def _from_deva(deva: str, lang: str) -> str:
    if lang == "ta":
        return _to_tamil(deva)
    d = deva.replace("ॉ", "ो").replace("ऑ", "ओ").replace("ॅ", "े").replace("ऍ", "ए").replace("़", "")
    if lang in _DRAVIDIAN and d and d[-1] not in _MATRAS and "क" <= d[-1] <= "ह":
        d += "्"
    return indic.from_devanagari(d, "bn" if lang == "as" else lang)   # Assamese is written with Bengali letters


def _word(word: str, lang: str) -> str | None:
    key = word.lower()
    if lang == "ta" and key in TAMIL:
        return TAMIL[key]
    if key in DEVA:
        deva = DEVA[key]
    elif lang in ("hi", "mr"):
        return None          # Devanagari voices read unknown English words well: keep them
    elif len(key) <= 3 and word.isupper():
        return None          # unknown acronym: leave as is
    else:
        deva = _rough_deva(word)
    return deva if lang in ("hi", "mr") else _from_deva(deva, lang)


_LATIN = re.compile(r"[A-Za-z]+")
_INDIC = "ऀ-෿"


def to_native(text: str, lang: str) -> str:
    """Rewrite Latin words in `text` in the script of `lang` (no change for English)."""
    if lang == "en" or lang not in indic.LOCALES or not _LATIN.search(text or ""):
        return text
    if not re.search(f"[{_INDIC}]", text):
        return text          # all Latin (English or romanised "aap ka order"): the voice reads it as written
    t = _LATIN.sub(lambda m: _word(m.group(0), lang) or m.group(0), text)
    if lang == "ta":         # "டிரேடர்ஸ்-ஓட" -> "டிரேடர்ஸோட": consonant + vowel letter becomes one syllable
        t = re.sub(r"்-([அஆஇஈஉஊஎஏஐஒஓஔ])", lambda m: _TA_JOIN[m.group(1)], t)
    # "மாரிகோ-வோட" -> "மாரிகோவோட": the hyphen would be read as a pause
    return re.sub(rf"(?<=[{_INDIC}])-(?=[{_INDIC}])", "", t)


_TA_JOIN = {"அ": "", "ஆ": "ா", "இ": "ி", "ஈ": "ீ", "உ": "ு", "ஊ": "ூ", "எ": "ெ", "ஏ": "ே", "ஐ": "ை",
            "ஒ": "ொ", "ஓ": "ோ", "ஔ": "ௌ"}
