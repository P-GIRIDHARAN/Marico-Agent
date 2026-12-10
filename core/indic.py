"""Indic-language understanding for the offline engine.

How it works (no ML, no network):
 1. Any Indic script (Bengali/Assamese, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam) is mapped
    to Devanagari by Unicode block offset (the scripts share the ISCII layout), then romanised.
 2. A per-language lexicon (written in the NATIVE script and romanised with the same function, so the
    two always line up) rewrites words into the canonical Hinglish/English tokens the rest of the NLU
    already understands: yes/no, send, busy, call later, don't call, complaint, discount, numbers,
    units, brand and product names, times, "same as last time", etc.
 3. Stems match word prefixes, which copes with agglutinative suffixes (Tamil "பாராசூட்டுக்கு",
    Telugu "ప్యాకెట్లు", Malayalam "പാക്കറ്റ്‌").
"""
from __future__ import annotations

import difflib
import re
import unicodedata

LANG_CODES = {"Hindi": "hi", "English": "en", "Tamil": "ta", "Telugu": "te", "Kannada": "kn",
              "Malayalam": "ml", "Marathi": "mr", "Gujarati": "gu", "Bengali": "bn", "Odia": "or",
              "Assamese": "as"}
LANG_NAMES = {v: k for k, v in LANG_CODES.items()}
LOCALES = {"hi": "hi-IN", "en": "en-IN", "ta": "ta-IN", "te": "te-IN", "kn": "kn-IN", "ml": "ml-IN",
           "mr": "mr-IN", "gu": "gu-IN", "bn": "bn-IN", "or": "or-IN", "as": "as-IN"}

BLOCKS = {"bn": 0x0980, "gu": 0x0A80, "or": 0x0B00, "ta": 0x0B80, "te": 0x0C00, "kn": 0x0C80, "ml": 0x0D00}
SPECIAL = {
    "ৰ": "र", "ৱ": "व",            # Assamese ra, wa
    "য়": "य", "ৎ": "त्",      # Bengali ya, khanda ta
    "ড়": "ड़", "ঢ়": "ढ़",            # Bengali rra, rha
    "ୟ": "य", "ୱ": "व",            # Odia yya, wa
    "ଡ଼": "ड़", "ଢ଼": "ढ़",
    "ൺ": "ण्", "ൻ": "न्", "ർ": "र्",   # Malayalam chillus
    "ൽ": "ल्", "ൾ": "ळ्", "ൿ": "क्",
    "ൗ": "", "ௗ": "", "ୗ": "", "ౖ": "", "ೕ": "", "ೖ": "",  # length marks
    "‌": "", "‍": "",
}


def script_of(text: str) -> str | None:
    """Dominant script: 'deva', 'bn', 'gu', 'or', 'ta', 'te', 'kn', 'ml', 'latin' or None."""
    counts: dict[str, int] = {}
    for ch in text or "":
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            k = "deva"
        elif any(b <= cp < b + 0x80 for b in BLOCKS.values()):
            k = next(s for s, b in BLOCKS.items() if b <= cp < b + 0x80)
        elif ch.isascii() and ch.isalpha():
            k = "latin"
        else:
            continue
        counts[k] = counts.get(k, 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


def has_assamese_letters(text: str) -> bool:
    return "ৰ" in text or "ৱ" in text


def to_devanagari(text: str) -> str:
    out = []
    for ch in unicodedata.normalize("NFC", text or ""):
        if ch in SPECIAL:
            out.append(SPECIAL[ch])
            continue
        cp = ord(ch)
        for b in BLOCKS.values():
            if b <= cp < b + 0x80:
                off = cp - b
                if 0x66 <= off <= 0x6F:             # native digits
                    out.append(str(off - 0x66))
                else:
                    out.append(chr(0x0900 + off))
                break
        else:
            out.append(ch)
    return "".join(out)


def from_devanagari(text: str, lang: str) -> str:
    """Inverse of to_devanagari for one target script (used when Odia speech is transcribed as Hindi)."""
    base = BLOCKS[lang]
    out = []
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            cand = chr(base + (cp - 0x0900))
            out.append(cand if unicodedata.name(cand, "") else ch)
        else:
            out.append(ch)
    return "".join(out)


# --------------------------------------------------------------- raw romanisation (shared)
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o",
      "औ": "au", "ऋ": "ri", "ऑ": "o", "ऎ": "e", "ऒ": "o", "ॲ": "e"}
_M = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
      "ृ": "ri", "ॉ": "o", "ॅ": "e", "ॆ": "e", "ॊ": "o", "ं": "n", "ँ": "n", "ः": "h", "्": ""}
_C = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
              ["k", "kh", "g", "gh", "n", "ch", "chh", "j", "jh", "n", "t", "th", "d", "dh", "n", "t", "th",
               "d", "dh", "n", "p", "ph", "b", "bh", "m", "y", "r", "l", "v", "sh", "sh", "s", "h"]))
_C.update({"क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "d", "ढ़": "dh", "फ़": "f", "ळ": "l",
           "ऴ": "zh", "ऱ": "r", "ऩ": "n", "य़": "y"})


def romanize_deva(word: str) -> str:
    out, i = [], 0
    w = unicodedata.normalize("NFC", word)
    while i < len(w):
        ch = w[i]
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if ch in _C:
            base = _C[ch]
            if nxt == "़":
                i += 1
                nxt = w[i + 1] if i + 1 < len(w) else ""
            if nxt in _M:
                out.append(base + _M[nxt])
                i += 2
                continue
            out.append(base + ("" if i == len(w) - 1 else "a"))
        elif ch in _V:
            out.append(_V[ch])
        elif ch in _M:
            out.append(_M[ch])
        elif ch == "़":
            pass
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def romanize(text: str) -> str:
    """Any Indic script -> simple lowercase romanisation (digits kept, spaces between digit/letters)."""
    deva = to_devanagari(text)
    rom = re.sub(r"[ऀ-ॿ]+", lambda m: romanize_deva(m.group(0)), deva)
    rom = rom.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    rom = re.sub(r"(\d)([^\d\s\.,])", r"\1 \2", rom)
    rom = re.sub(r"([^\d\s\.,])(\d)", r"\1 \2", rom)
    return rom.lower()


# --------------------------------------------------------------- lexicons
# Format: "native|variant|variant": canonical. A leading "=" forces exact-word match; otherwise keys of
# 5+ romanised characters match as word prefixes (suffix-tolerant), shorter keys match whole words.
COMMON = {  # English/trade loanwords written in each script are added per language below
}

LEX: dict[str, dict[str, str]] = {
"ta": {
    "ஆமா|ஆமாம்|ஆம்|ஆமாங்க": "haan", "சரி|சரிங்க|ஓகே|ஓக்கே": "theek hai", "இல்லை|இல்ல|இல்லீங்க": "nahi",
    "வேண்டாம்|வேணாம்|வேண்டா": "nahi chahiye", "அனுப்புங்க|அனுப்பு|அனுப்பிடுங்க|அனுப்புங்கள்|கொடுங்க|போடுங்க|குடுங்க": "bhej do",
    "பிஸி|பிஸியா|வேலையா": "busy", "பிறகு|அப்புறமா|கழித்து|அப்பறம் கால்": "baad mein",
    "கூப்பிடுங்க|கால் பண்ணுங்க|போன் பண்ணுங்க|கால் பண்ணுங்கள்": "call karna",
    "கூப்பிடாதீங்க|கால் பண்ணாதீங்க|போன் பண்ணாதீங்க|கால் செய்ய வேண்டாம்|கால் பண்ண வேண்டாம்": "call mat karna",
    "திரும்ப|மறுபடியும்|மறுபடி": "dobara", "கால்|போன்|ஃபோன்": "call",
    "மனிதர்|மனுஷன்|ஆளோட|நபர்": "insaan", "மேனேஜர்": "manager", "ரெப்ரசென்டேடிவ்|சேல்ஸ்மேன்|சேல்ஸ் ரெப்": "representative",
    "புகார்|கம்ப்ளைண்ட்": "complaint", "குறைவா|குறைவாக|கம்மியா|கம்மி": "kam", "வந்தது|வந்துச்சு|வந்தன": "aaya",
    "தப்பா|தப்பான|தவறான|தப்பு|ராங்": "galat", "சேதம்|டேமேஜ்|உடைஞ்ச|லீக்": "damaged",
    "டிஸ்கவுண்ட்|தள்ளுபடி|கழிவு": "discount", "ஸ்கீம்": "scheme", "ஆஃபர்|ஆபர்": "offer", "மலிவா|மலிவு|சீப்பா": "sasta",
    "ஸ்டாக்": "stock", "ஃபுல்|புல்|நிறைய": "full", "இருக்கு|உள்ளது": "hai", "இருக்கா|இருக்கிறதா|கிடைக்குமா": "hai kya",
    "நம்பர்": "number", "ஓனர்|முதலாளி|ஐயா இல்லை": "owner", "இப்போ|இப்ப|இப்போது": "abhi",
    "விலை|ரேட்": "rate", "எவ்வளவு": "kitne ka", "சைஸ்|அளவுகள்": "size", "எந்த|எந்தெந்த": "kaunsa",
    "அவ்வளவுதான்|போதும்|அவ்ளோதான்|வேற ஒன்னும் இல்ல": "bas itna", "போன தடவை|போன முறை|கடந்த முறை|போனதடவை": "pichhli baar",
    "மாதிரியே|மாதிரி|போலவே|அதே அளவு": "jitna", "கொஞ்சம்": "thoda", "அதிகமா|அதிகம்|கூடுதலா|ஜாஸ்தி": "zyada",
    "பீஸ்|பீசு|எண்ணம்": "piece", "பாக்கெட்|பேக்|பாக்கட்": "packet", "பாட்டில்|பாட்டல்": "bottle",
    "பாக்ஸ்|பெட்டி|அட்டைப்பெட்டி|கார்ட்டன்": "box", "டஜன்|டசன்": "dozen", "லிட்டர்|லிட்டர்|லீட்டர்": "litre",
    "எம்எல்|மில்லி|எம் எல்": "ml", "கிராம்": "g", "கிலோ": "kg",
    "பாராசூட்|பாராச்சூட்|பேராசூட்|பாரசூட்": "parachute", "சஃபோலா|சபோலா|சஃபோல|சாஃபோலா": "saffola",
    "லிவான்|லிவோன்|லைவான்": "livon", "செட் வெட்|செட்வெட்": "setwet", "நிஹார்|நிகார்": "nihar",
    "கோல்ட்|கோல்டு": "gold", "ஆக்டிவ்": "active", "ஓட்ஸ்": "oats", "மசாலா": "masala", "ஹனி|தேன்": "honey",
    "பீநட் பட்டர்|பீனட் பட்டர்|வேர்க்கடலை வெண்ணெய்": "peanutbutter", "சீரம்": "serum", "ஜெல்": "gel",
    "டியோ|டியோடரண்ட்|ஸ்ப்ரே": "deo", "க்ரீம்|கிரீம்": "cream", "ஜாஸ்மின்|மல்லிகை": "jasmine",
    "அலோவேரா|கற்றாழை|அலோ வேரா": "aloe", "தேங்காய் எண்ணெய்|தேங்காய்": "coconut", "அட்வான்ஸ்டு|அட்வான்ஸ்ட்": "advansed",
    "சின்ன|சிறிய|சின்னது": "chhota", "பெரிய|பெருசு": "bada",
    "மணிக்கு|மணி": "baje", "சாயங்காலம்|மாலை|சாயந்திரம்": "shaam", "காலை|காலையில": "subah",
    "நாளைக்கு|நாளை": "kal", "அடுத்த வாரம்": "next week", "யாரு|யார்": "kaun", "ரோபோ|ரோபோட்": "robot",
    "புரியல|புரியவில்லை|திரும்ப சொல்லுங்க": "repeat", "கன்ஃபார்ம்|கன்பார்ம்|உறுதி": "confirm", "ஆர்டர்": "order",
    "மற்றும்|அப்புறம்|அதோட|கூட": "aur", "இங்கிலீஷ்|ஆங்கிலம்|இங்கிலிஷ்": "english", "ஹிந்தி|இந்தி": "hindi",
    "தமிழ்": "tamil", "டாபர்": "dabur", "பஜாஜ்": "bajaj", "இமாமி": "emami", "பதஞ்சலி": "patanjali", "பார்ச்சூன்": "fortune",
    "=ஒன்று|=ஒண்ணு": "1", "=ஒரு": "ek", "இரண்டு|ரெண்டு": "2", "மூன்று|மூணு": "3", "நான்கு|நாலு": "4",
    "ஐந்து|அஞ்சு": "5", "=ஆறு": "6", "=ஏழு": "7", "=எட்டு": "8", "ஒன்பது": "9", "பத்து": "10",
    "பதினொன்று|பதினொண்ணு": "11", "பன்னிரண்டு|பன்னெண்டு": "12", "பதினைந்து|பதினஞ்சு": "15", "இருபது": "20",
    "இருபத்தைந்து|இருபத்தஞ்சு": "25", "முப்பது": "30", "ஐம்பது": "50", "நூறு": "100",
},
"te": {
    "అవును|ఔను|హా|అవునండి": "haan", "సరే|సరేనండి|ఓకే|అలాగే": "theek hai", "లేదు|కాదు|లేదండి": "nahi",
    "వద్దు|వద్దండి|అక్కర్లేదు": "nahi chahiye", "పంపండి|పంపు|పంపించండి|ఇవ్వండి|వేయండి": "bhej do",
    "బిజీ|బిజీగా": "busy", "తర్వాత|తరువాత|ఆ తర్వాత": "baad mein",
    "కాల్ చేయండి|ఫోన్ చేయండి|కాల్ చెయ్యండి": "call karna",
    "కాల్ చేయకండి|ఫోన్ చేయకండి|కాల్ చెయ్యొద్దు|కాల్ చేయొద్దు": "call mat karna",
    "మళ్ళీ|మళ్లీ": "dobara", "కాల్|ఫోన్": "call", "మనిషి|వ్యక్తి": "insaan", "మేనేజర్": "manager",
    "రిప్రజెంటేటివ్|సేల్స్మన్|సేల్స్ రెప్": "representative", "ఫిర్యాదు|కంప్లైంట్": "complaint",
    "తక్కువ": "kam", "వచ్చింది|వచ్చాయి": "aaya", "తప్పు|తప్పుడు|రాంగ్": "galat", "పాడైన|డ్యామేజ్|పగిలిన|లీక్": "damaged",
    "డిస్కౌంట్|తగ్గింపు": "discount", "స్కీమ్|స్కీం": "scheme", "ఆఫర్": "offer", "చౌక|చీప్": "sasta",
    "స్టాక్": "stock", "ఫుల్|నిండా": "full", "ఉంది|ఉన్నాయి": "hai", "ఉందా|దొరుకుతుందా": "hai kya",
    "నంబర్|నెంబర్": "number", "ఓనర్|యజమాని": "owner", "ఇప్పుడు": "abhi", "ధర|రేట్": "rate", "ఎంత": "kitne ka",
    "సైజ్|సైజులు": "size", "=ఏ|ఏయే": "kaunsa", "అంతే|చాలు|ఇంకేమీ వద్దు": "bas itna",
    "పోయిన సారి|గత సారి|క్రితం సారి|లాస్ట్ టైమ్": "pichhli baar", "లాగే|లాగా|అంతే మొత్తం": "jitna",
    "కొంచెం": "thoda", "ఎక్కువ|ఎక్కువగా": "zyada", "పీస్|పీసులు": "piece", "ప్యాకెట్|ప్యాక్": "packet",
    "బాటిల్|సీసా": "bottle", "బాక్స్|పెట్టె|డబ్బా|కార్టన్": "box", "డజను|డజన్": "dozen", "లీటర్|లీటరు": "litre",
    "ఎంఎల్|మిల్లీ|ఎం ఎల్": "ml", "గ్రాము|గ్రాం|గ్రాములు": "g", "కిలో": "kg",
    "పారాచూట్|ప్యారాచూట్|పారాషూట్": "parachute", "సఫోలా|సఫోల": "saffola", "లివాన్|లివోన్": "livon",
    "సెట్ వెట్|సెట్వెట్": "setwet", "నిహార్": "nihar", "గోల్డ్": "gold", "యాక్టివ్|ఆక్టివ్": "active", "ఓట్స్": "oats",
    "మసాలా": "masala", "హనీ|తేనె": "honey", "పీనట్ బటర్|పల్లీ వెన్న": "peanutbutter", "సీరం|సీరమ్": "serum",
    "జెల్": "gel", "డియో|డియోడరెంట్|స్ప్రే": "deo", "క్రీమ్|క్రీం": "cream", "జాస్మిన్|మల్లె": "jasmine",
    "అలోవెరా|కలబంద|అలో వెరా": "aloe", "కొబ్బరి నూనె|కొబ్బరి": "coconut", "అడ్వాన్స్డ్": "advansed",
    "చిన్న|చిన్నది": "chhota", "పెద్ద|పెద్దది": "bada", "గంటలకు|గంటకి|గంటలు": "baje", "సాయంత్రం": "shaam",
    "ఉదయం|పొద్దున": "subah", "రేపు": "kal", "వచ్చే వారం": "next week", "ఎవరు": "kaun", "రోబో|రోబోట్": "robot",
    "అర్థం కాలేదు|మళ్ళీ చెప్పండి": "repeat", "కన్ఫర్మ్|కన్ఫర్మ్ చేయండి|ఖరారు": "confirm", "ఆర్డర్": "order",
    "మరియు|ఇంకా|కూడా": "aur", "ఇంగ్లీష్|ఇంగ్లిష్|ఆంగ్లం": "english", "హిందీ": "hindi", "తెలుగు": "telugu",
    "డాబర్": "dabur", "బజాజ్": "bajaj", "ఇమామి": "emami", "పతంజలి": "patanjali", "ఫార్చ్యూన్": "fortune",
    "ఒకటి": "1", "=ఒక": "ek", "రెండు": "2", "మూడు": "3", "నాలుగు": "4", "ఐదు": "5", "=ఆరు": "6",
    "=ఏడు": "7", "ఎనిమిది": "8", "తొమ్మిది": "9", "=పది": "10", "పదకొండు": "11", "పన్నెండు": "12",
    "పదిహేను": "15", "ఇరవై ఐదు": "25", "ఇరవై": "20", "ముప్పై": "30", "యాభై": "50", "వంద": "100",
},
"kn": {
    "ಹೌದು|ಹಾ|ಹೂಂ|ಹೌದ್ರಿ": "haan", "ಸರಿ|ಓಕೆ|ಆಯ್ತು|ಸರಿ ಸರಿ": "theek hai", "ಇಲ್ಲ|ಇಲ್ರಿ": "nahi",
    "ಬೇಡ|ಬೇಡರಿ|ಬೇಡಾ": "nahi chahiye", "ಕಳುಹಿಸಿ|ಕಳಿಸಿ|ಕಳುಹಿಸು|ಕೊಡಿ|ಹಾಕಿ": "bhej do",
    "ಬ್ಯುಸಿ|ಬಿಜಿ|ಕೆಲಸದಲ್ಲಿ": "busy", "ಆಮೇಲೆ|ನಂತರ|ಬಳಿಕ": "baad mein",
    "ಕಾಲ್ ಮಾಡಿ|ಫೋನ್ ಮಾಡಿ|ಕರೆ ಮಾಡಿ": "call karna",
    "ಕಾಲ್ ಮಾಡಬೇಡಿ|ಫೋನ್ ಮಾಡಬೇಡಿ|ಕರೆ ಮಾಡಬೇಡಿ": "call mat karna", "ಮತ್ತೆ|ಮತ್ತೊಮ್ಮೆ|ಪುನಃ": "dobara",
    "ಕಾಲ್|ಫೋನ್|ಕರೆ": "call", "ಮನುಷ್ಯ|ವ್ಯಕ್ತಿ": "insaan", "ಮ್ಯಾನೇಜರ್": "manager",
    "ರೆಪ್ರೆಸೆಂಟೇಟಿವ್|ಸೇಲ್ಸ್ಮನ್|ಸೇಲ್ಸ್ ರೆಪ್": "representative", "ದೂರು|ಕಂಪ್ಲೇಂಟ್": "complaint",
    "ಕಡಿಮೆ": "kam", "ಬಂತು|ಬಂದಿದೆ|ಬಂದವು": "aaya", "ತಪ್ಪು|ರಾಂಗ್": "galat", "ಹಾಳಾದ|ಡ್ಯಾಮೇಜ್|ಒಡೆದ|ಲೀಕ್": "damaged",
    "ಡಿಸ್ಕೌಂಟ್|ರಿಯಾಯಿತಿ": "discount", "ಸ್ಕೀಮ್": "scheme", "ಆಫರ್": "offer", "ಅಗ್ಗ|ಚೀಪ್": "sasta",
    "ಸ್ಟಾಕ್": "stock", "ಫುಲ್|ತುಂಬಾ ಇದೆ": "full", "ಇದೆ|ಇವೆ": "hai", "ಇದೆಯಾ|ಸಿಗುತ್ತಾ": "hai kya",
    "ನಂಬರ್": "number", "ಓನರ್|ಮಾಲೀಕ|ಮಾಲೀಕರು": "owner", "ಈಗ": "abhi", "ಬೆಲೆ|ರೇಟ್": "rate", "ಎಷ್ಟು": "kitne ka",
    "ಸೈಜ್|ಗಾತ್ರ": "size", "ಯಾವ|ಯಾವ್ಯಾವ": "kaunsa", "ಅಷ್ಟೇ|ಸಾಕು|ಬೇರೆ ಏನೂ ಬೇಡ": "bas itna",
    "ಹಿಂದಿನ ಸಲ|ಕಳೆದ ಸಲ|ಹೋದ ಸಲ|ಲಾಸ್ಟ್ ಟೈಮ್": "pichhli baar", "ಹಾಗೆ|ಅಷ್ಟೇ ಪ್ರಮಾಣ|ತರಹ": "jitna",
    "ಸ್ವಲ್ಪ": "thoda", "ಜಾಸ್ತಿ|ಹೆಚ್ಚು": "zyada", "ಪೀಸ್|ಪೀಸುಗಳು": "piece", "ಪ್ಯಾಕೆಟ್|ಪ್ಯಾಕ್": "packet",
    "ಬಾಟಲ್|ಬಾಟಲಿ": "bottle", "ಬಾಕ್ಸ್|ಪೆಟ್ಟಿಗೆ|ಡಬ್ಬ|ಕಾರ್ಟನ್": "box", "ಡಜನ್": "dozen", "ಲೀಟರ್": "litre",
    "ಎಂಎಲ್|ಮಿಲ್ಲಿ|ಎಂ ಎಲ್": "ml", "ಗ್ರಾಂ|ಗ್ರಾಮ್": "g", "ಕಿಲೋ|ಕೆಜಿ": "kg",
    "ಪ್ಯಾರಾಚೂಟ್|ಪ್ಯಾರಾಶೂಟ್|ಪಾರಾಚೂಟ್": "parachute", "ಸಫೋಲಾ|ಸಫೋಲ": "saffola", "ಲಿವಾನ್|ಲಿವೋನ್": "livon",
    "ಸೆಟ್ ವೆಟ್|ಸೆಟ್ವೆಟ್": "setwet", "ನಿಹಾರ್": "nihar", "ಗೋಲ್ಡ್": "gold", "ಆಕ್ಟಿವ್|ಆಕ್ಟೀವ್": "active",
    "ಓಟ್ಸ್": "oats", "ಮಸಾಲಾ|ಮಸಾಲೆ": "masala", "ಹನಿ|ಜೇನು": "honey", "ಪೀನಟ್ ಬಟರ್|ಕಡಲೆಕಾಯಿ ಬೆಣ್ಣೆ": "peanutbutter",
    "ಸೀರಮ್|ಸೀರಂ": "serum", "ಜೆಲ್": "gel", "ಡಿಯೋ|ಡಿಯೋಡರೆಂಟ್|ಸ್ಪ್ರೇ": "deo", "ಕ್ರೀಮ್|ಕ್ರೀಂ": "cream",
    "ಜಾಸ್ಮಿನ್|ಮಲ್ಲಿಗೆ": "jasmine", "ಅಲೋವೆರಾ|ಲೋಳೆಸರ|ಅಲೋ ವೆರಾ": "aloe", "ತೆಂಗಿನ ಎಣ್ಣೆ|ಕೊಬ್ಬರಿ ಎಣ್ಣೆ|ತೆಂಗಿನ": "coconut",
    "ಅಡ್ವಾನ್ಸ್ಡ್": "advansed", "ಚಿಕ್ಕ|ಸಣ್ಣ": "chhota", "ದೊಡ್ಡ": "bada", "ಗಂಟೆಗೆ|ಗಂಟೆ": "baje", "ಸಂಜೆ": "shaam",
    "ಬೆಳಿಗ್ಗೆ|ಬೆಳಗ್ಗೆ": "subah", "ನಾಳೆ": "kal", "ಮುಂದಿನ ವಾರ": "next week", "ಯಾರು": "kaun", "ರೋಬೋ|ರೋಬೋಟ್": "robot",
    "ಅರ್ಥ ಆಗಲಿಲ್ಲ|ಮತ್ತೆ ಹೇಳಿ": "repeat", "ಕನ್ಫರ್ಮ್|ಖಚಿತ": "confirm", "ಆರ್ಡರ್": "order",
    "ಮತ್ತು|ಜೊತೆಗೆ|ಇನ್ನೂ": "aur", "ಇಂಗ್ಲಿಷ್|ಇಂಗ್ಲೀಷ್": "english", "ಹಿಂದಿ": "hindi", "ಕನ್ನಡ": "kannada",
    "ಡಾಬರ್": "dabur", "ಬಜಾಜ್": "bajaj", "ಇಮಾಮಿ": "emami", "ಪತಂಜಲಿ": "patanjali", "ಫಾರ್ಚೂನ್": "fortune",
    "=ಒಂದು": "1", "ಎರಡು": "2", "ಮೂರು": "3", "ನಾಲ್ಕು": "4", "=ಐದು": "5", "=ಆರು": "6", "=ಏಳು": "7",
    "=ಎಂಟು": "8", "ಒಂಬತ್ತು": "9", "ಹತ್ತು": "10", "ಹನ್ನೊಂದು": "11", "ಹನ್ನೆರಡು": "12", "ಹದಿನೈದು": "15",
    "ಇಪ್ಪತ್ತೈದು": "25", "ಇಪ್ಪತ್ತು": "20", "ಮೂವತ್ತು": "30", "ಐವತ್ತು": "50", "ನೂರು": "100",
},
"ml": {
    "അതെ|ആ|ഉവ്വ്|അതേ": "haan", "ശരി|ഓക്കെ|ഓക്കേ|ശെരി": "theek hai", "ഇല്ല|അല്ല": "nahi",
    "വേണ്ട|വേണ്ടാ": "nahi chahiye", "അയക്കൂ|അയക്ക്|അയച്ചോളൂ|തരൂ|തന്നോളൂ|അയക്കണം": "bhej do",
    "ബിസി|തിരക്കിലാണ്|തിരക്കാണ്": "busy", "പിന്നീട്|ശേഷം|കഴിഞ്ഞ്": "baad mein",
    "വിളിക്കൂ|വിളിക്ക്|വിളിച്ചോളൂ|കോൾ ചെയ്യൂ": "call karna",
    "വിളിക്കരുത്|വിളിക്കേണ്ട|കോൾ ചെയ്യരുത്": "call mat karna", "വീണ്ടും": "dobara",
    "കോൾ|ഫോൺ": "call", "മനുഷ്യ|ആളുമായി|ഒരാളുമായി": "insaan", "മാനേജർ": "manager",
    "റെപ്രസന്റേറ്റീവ്|സെയിൽസ്മാൻ|സെയിൽസ് റെപ്": "representative", "പരാതി|കംപ്ലൈന്റ്": "complaint",
    "കുറവ്|കുറച്ചേ": "kam", "വന്നു|വന്നത്": "aaya", "തെറ്റ്|തെറ്റായ|റോങ്": "galat", "കേടായ|ഡാമേജ്|പൊട്ടിയ|ലീക്ക്": "damaged",
    "ഡിസ്കൗണ്ട്|കിഴിവ്": "discount", "സ്കീം": "scheme", "ഓഫർ": "offer", "വിലക്കുറവ്|ചീപ്പ്": "sasta",
    "സ്റ്റോക്ക്": "stock", "ഫുൾ|നിറയെ": "full", "ഉണ്ട്": "hai", "ഉണ്ടോ|കിട്ടുമോ": "hai kya", "നമ്പർ": "number",
    "ഓണർ|മുതലാളി": "owner", "ഇപ്പോൾ|ഇപ്പൊ": "abhi", "വില|റേറ്റ്": "rate", "എത്ര": "kitne ka",
    "സൈസ്|സൈസുകൾ": "size", "ഏത്|ഏതൊക്കെ": "kaunsa", "മതി|അത്രയേ ഉള്ളൂ|വേറെ ഒന്നും വേണ്ട": "bas itna",
    "കഴിഞ്ഞ തവണ|കഴിഞ്ഞ പ്രാവശ്യം|ലാസ്റ്റ് ടൈം": "pichhli baar", "പോലെ|അത്രയും": "jitna",
    "കുറച്ച്": "thoda", "കൂടുതൽ": "zyada", "പീസ്|പീസുകൾ": "piece", "പാക്കറ്റ്|പാക്ക്": "packet",
    "ബോട്ടിൽ|കുപ്പി": "bottle", "ബോക്സ്|പെട്ടി|കാർട്ടൺ": "box", "ഡസൻ": "dozen", "ലിറ്റർ": "litre",
    "എംഎൽ|മില്ലി|എം എൽ": "ml", "ഗ്രാം": "g", "കിലോ": "kg",
    "പാരച്യൂട്ട്|പാരാഷൂട്ട്|പാരച്ചൂട്ട്|പാരാച്യൂട്ട്": "parachute", "സഫോള|സഫോളാ": "saffola", "ലിവോൺ|ലിവോൻ": "livon",
    "സെറ്റ് വെറ്റ്|സെറ്റ്വെറ്റ്": "setwet", "നിഹാർ": "nihar", "ഗോൾഡ്": "gold", "ആക്ടീവ്|ആക്ടിവ്": "active",
    "ഓട്സ്": "oats", "മസാല": "masala", "ഹണി|തേൻ": "honey", "പീനട്ട് ബട്ടർ|നിലക്കടല വെണ്ണ": "peanutbutter",
    "സിറം|സീറം": "serum", "ജെൽ": "gel", "ഡിയോ|ഡിയോഡറന്റ്|സ്പ്രേ": "deo", "ക്രീം": "cream",
    "ജാസ്മിൻ|മുല്ല": "jasmine", "അലോവേര|കറ്റാർവാഴ|അലോ വേര": "aloe", "വെളിച്ചെണ്ണ|തേങ്ങ എണ്ണ|തേങ്ങ": "coconut",
    "അഡ്വാൻസ്ഡ്": "advansed", "ചെറിയ|ചെറുത്": "chhota", "വലിയ|വലുത്": "bada", "മണിക്ക്|മണി": "baje",
    "വൈകുന്നേരം|വൈകിട്ട്": "shaam", "രാവിലെ": "subah", "നാളെ": "kal", "അടുത്ത ആഴ്ച": "next week",
    "ആരാണ്|ആര്": "kaun", "റോബോട്ട്|റോബോ": "robot", "മനസ്സിലായില്ല|വീണ്ടും പറയൂ": "repeat",
    "കൺഫേം|കൺഫർമ്|ഉറപ്പിക്കൂ": "confirm", "ഓർഡർ": "order", "പിന്നെ|കൂടെ|കൂടാതെ": "aur",
    "ഇംഗ്ലീഷ്|ഇംഗ്ലിഷ്": "english", "ഹിന്ദി": "hindi", "മലയാളം": "malayalam", "ഡാബർ": "dabur",
    "ബജാജ്": "bajaj", "ഇമാമി": "emami", "പതഞ്ജലി": "patanjali", "ഫോർച്യൂൺ": "fortune",
    "ഒന്ന്": "1", "=ഒരു": "ek", "രണ്ട്": "2", "മൂന്ന്": "3", "=നാല്": "4", "അഞ്ച്": "5", "=ആറ്": "6",
    "=ഏഴ്": "7", "=എട്ട്": "8", "ഒൻപത്|ഒമ്പത്": "9", "പത്ത്": "10", "പതിനൊന്ന്": "11", "പന്ത്രണ്ട്": "12",
    "പതിനഞ്ച്": "15", "ഇരുപത്തഞ്ച്|ഇരുപത്തിയഞ്ച്": "25", "ഇരുപത്": "20", "മുപ്പത്": "30", "അമ്പത്": "50", "നൂറ്": "100",
},
"mr": {
    "हो|होय|हां|हो ना": "haan", "ठीक आहे|बरं|ठिक आहे|चालेल|ओके": "theek hai", "नाही|नाय": "nahi",
    "नको|नकोय|नको आहे": "nahi chahiye", "पाठवा|पाठवून द्या|द्या|पाठव": "bhej do",
    "बिझी|बिजी|कामात": "busy", "नंतर|मग": "baad mein", "फोन करा|कॉल करा": "call karna",
    "फोन करू नका|कॉल करू नका|फोन नका करू": "call mat karna", "पुन्हा|परत": "dobara", "फोन|कॉल": "call",
    "माणूस|माणसाशी|व्यक्ती": "insaan", "मॅनेजर": "manager", "रिप्रेझेंटेटिव्ह|सेल्समन|सेल्स रिप": "representative",
    "तक्रार|कंप्लेंट": "complaint", "कमी": "kam", "आलं|आला|आले|आली": "aaya", "चुकीचं|चुकीचा|चुकीचे|रॉंग": "galat",
    "खराब|फुटलेले|डॅमेज|लीक": "damaged", "डिस्काउंट|सवलत|सूट": "discount", "स्कीम": "scheme", "ऑफर": "offer",
    "स्वस्त": "sasta", "स्टॉक": "stock", "फुल|भरलेला|भरपूर": "full", "आहे|आहेत": "hai", "आहे का|मिळेल का": "hai kya",
    "नंबर": "number", "मालक|शेठ": "owner", "आता": "abhi", "किंमत|भाव|रेट": "rate", "किती": "kitne ka",
    "साइज|साईज|आकार": "size", "कोणते|कोणता|कोणती": "kaunsa", "बस|एवढंच|इतकंच|बाकी काही नको": "bas itna",
    "मागच्या वेळी|मागच्या वेळेस|मागील वेळी|लास्ट टाइम": "pichhli baar", "सारखं|इतकं|तेवढंच|तेवढे": "jitna",
    "थोडं|थोडे": "thoda", "जास्त": "zyada", "पीस|नग": "piece", "पॅकेट|पाकीट|पॅक": "packet", "बाटली|बॉटल": "bottle",
    "बॉक्स|खोका|डबा|कार्टन": "box", "डझन": "dozen", "लिटर": "litre", "एमएल|मिली": "ml", "ग्रॅम|ग्राम": "g",
    "किलो": "kg", "पॅराशूट|पॅराशुट|पेराशूट|पैराशूट": "parachute", "सफोला": "saffola", "लिवॉन|लिव्हॉन|लिवोन": "livon",
    "सेट वेट|सेटवेट": "setwet", "निहार": "nihar", "गोल्ड": "gold", "ॲक्टिव्ह|एक्टिव|अ‍ॅक्टिव्ह": "active",
    "ओट्स": "oats", "मसाला": "masala", "हनी|मध": "honey", "पीनट बटर": "peanutbutter", "सीरम": "serum",
    "जेल": "gel", "डिओ|डिओडरंट|स्प्रे": "deo", "क्रीम": "cream", "जास्मिन|चमेली|मोगरा": "jasmine",
    "ॲलोवेरा|कोरफड|एलोवेरा": "aloe", "खोबरेल तेल|नारळ तेल|खोबरेल": "coconut", "ॲडव्हान्स्ड|एडवांस्ड": "advansed",
    "छोटा|छोटी|लहान": "chhota", "मोठा|मोठी": "bada", "वाजता|वाजल्यानंतर": "baje", "संध्याकाळी": "shaam",
    "सकाळी": "subah", "उद्या": "kal", "पुढच्या आठवड्यात|पुढील आठवड्यात": "next week", "कोण": "kaun",
    "रोबोट": "robot", "समजलं नाही|पुन्हा सांगा": "repeat", "कन्फर्म": "confirm", "ऑर्डर": "order",
    "आणि|पण|सुद्धा": "aur", "इंग्लिश|इंग्रजी": "english", "हिंदी": "hindi", "मराठी": "marathi",
    "डाबर": "dabur", "बजाज": "bajaj", "इमामी": "emami", "पतंजली": "patanjali", "फॉर्च्यून": "fortune",
    "=एक": "ek", "दोन": "2", "तीन": "3", "चार": "4", "पाच": "5", "सहा": "6", "सात": "7", "आठ": "8",
    "नऊ": "9", "दहा": "10", "अकरा": "11", "बारा": "12", "पंधरा": "15", "पंचवीस": "25", "वीस": "20",
    "तीस": "30", "पन्नास": "50", "शंभर": "100",
},
"gu": {
    "હા|હાજી|હાં": "haan", "બરાબર|ઠીક છે|ઓકે|સારું|ચાલશે": "theek hai", "ના|નહીં|નથી": "nahi",
    "નથી જોઈતું|નથી જોઈતા|જરૂર નથી|ના જોઈએ": "nahi chahiye", "મોકલો|મોકલી દો|આપો|મોકલજો|મોકલી આપો": "bhej do",
    "બિઝી|વ્યસ્ત|કામમાં": "busy", "પછી|પછીથી|બાદ": "baad mein", "ફોન કરજો|કૉલ કરજો|ફોન કરો|કૉલ કરો": "call karna",
    "ફોન ન કરશો|કૉલ ન કરશો|ફોન નહીં કરતા|કૉલ નહીં કરતા": "call mat karna", "ફરીથી|ફરી": "dobara",
    "ફોન|કૉલ|કોલ": "call", "માણસ|વ્યક્તિ": "insaan", "મેનેજર": "manager",
    "રિપ્રેઝન્ટેટિવ|સેલ્સમેન|સેલ્સ રેપ": "representative", "ફરિયાદ|કમ્પ્લેન": "complaint", "ઓછું|ઓછા|ઓછો": "kam",
    "આવ્યું|આવ્યા|આવ્યો": "aaya", "ખોટું|ખોટો|ખોટા|રોંગ": "galat", "ખરાબ|તૂટેલું|ડેમેજ|લીક": "damaged",
    "ડિસ્કાઉન્ટ|છૂટ|વળતર": "discount", "સ્કીમ": "scheme", "ઑફર|ઓફર": "offer", "સસ્તું|સસ્તો": "sasta",
    "સ્ટોક|સ્ટૉક": "stock", "ફુલ|ભરેલો|પૂરતો": "full", "=છે": "hai", "છેને|મળશે": "hai kya",
    "નંબર": "number", "માલિક|શેઠ": "owner", "હમણાં|અત્યારે": "abhi", "ભાવ|કિંમત|રેટ": "rate",
    "કેટલા|કેટલું": "kitne ka", "સાઇઝ|સાઈઝ|માપ": "size", "કયા|કઈ|કયું": "kaunsa", "બસ|એટલું જ|બીજું કંઈ નહીં": "bas itna",
    "ગયા વખતે|ગયા વખત|છેલ્લી વખત|લાસ્ટ ટાઇમ": "pichhli baar", "જેટલું|જેટલા|જેવું": "jitna", "થોડું|થોડા": "thoda",
    "વધારે|વધુ": "zyada", "પીસ|નંગ": "piece", "પેકેટ|પેક": "packet", "બોટલ|બાટલી": "bottle",
    "બોક્સ|ખોખું|ડબ્બો|કાર્ટન": "box", "ડઝન": "dozen", "લિટર|લીટર": "litre", "એમએલ|મિલી|એમ એલ": "ml",
    "ગ્રામ": "g", "કિલો": "kg", "પેરાશૂટ|પેરાશુટ|પૅરાશૂટ": "parachute", "સફોલા": "saffola", "લિવોન|લીવોન": "livon",
    "સેટ વેટ|સેટવેટ": "setwet", "નિહાર": "nihar", "ગોલ્ડ": "gold", "એક્ટિવ": "active", "ઓટ્સ": "oats",
    "મસાલા": "masala", "હની|મધ": "honey", "પીનટ બટર": "peanutbutter", "સીરમ": "serum", "જેલ": "gel",
    "ડીઓ|ડિઓ|ડિઓડરન્ટ|સ્પ્રે": "deo", "ક્રીમ": "cream", "જાસ્મિન|ચમેલી|મોગરો": "jasmine",
    "એલોવેરા|કુંવારપાઠું": "aloe", "નાળિયેર તેલ|કોપરેલ|નાળિયેર": "coconut", "એડવાન્સ્ડ": "advansed",
    "નાની|નાનો|નાનું": "chhota", "મોટી|મોટો|મોટું": "bada", "વાગ્યે|વાગે": "baje", "સાંજે|સાંજ": "shaam",
    "સવારે|સવાર": "subah", "કાલે|આવતીકાલે": "kal", "આવતા અઠવાડિયે|આવતા વીકમાં": "next week", "કોણ": "kaun",
    "રોબોટ": "robot", "સમજાયું નહીં|ફરી કહો": "repeat", "કન્ફર્મ": "confirm", "ઓર્ડર|ઑર્ડર": "order",
    "અને|પણ": "aur", "ઇંગ્લિશ|અંગ્રેજી": "english", "હિન્દી": "hindi", "ગુજરાતી": "gujarati", "ડાબર": "dabur",
    "બજાજ": "bajaj", "ઇમામી": "emami", "પતંજલિ": "patanjali", "ફોર્ચ્યુન": "fortune",
    "=એક": "ek", "=બે": "2", "ત્રણ": "3", "=ચાર": "4", "પાંચ": "5", "=છ": "6", "=સાત": "7", "=આઠ": "8",
    "=નવ": "9", "=દસ": "10", "અગિયાર": "11", "=બાર": "12", "પંદર": "15", "પચીસ": "25", "=વીસ": "20",
    "ત્રીસ": "30", "પચાસ": "50", "=સો": "100",
},
"bn": {
    "হ্যাঁ|হ্যা|হুঁ|হাঁ": "haan", "ঠিক আছে|আচ্ছা|ওকে|ঠিক": "theek hai", "না|নাহ": "nahi",
    "লাগবে না|চাই না|দরকার নেই": "nahi chahiye", "পাঠান|পাঠিয়ে দিন|দিন|পাঠাবেন|দিয়ে দিন": "bhej do",
    "ব্যস্ত|বিজি": "busy", "পরে": "baad mein", "ফোন করবেন|কল করবেন|ফোন করুন|কল করুন": "call karna",
    "ফোন করবেন না|কল করবেন না|ফোন করবেন না আর": "call mat karna", "আবার": "dobara", "ফোন|কল": "call",
    "মানুষ|লোকের|ব্যক্তি": "insaan", "ম্যানেজার": "manager", "রিপ্রেজেন্টেটিভ|সেলসম্যান|সেলস রিপ": "representative",
    "অভিযোগ|কমপ্লেন": "complaint", "কম": "kam", "এসেছে|এসেছিল|এল": "aaya", "ভুল|রং": "galat",
    "নষ্ট|ভাঙা|ড্যামেজ|লিক": "damaged", "ডিসকাউন্ট|ছাড়": "discount", "স্কিম": "scheme", "অফার": "offer",
    "সস্তা": "sasta", "স্টক": "stock", "ফুল|ভর্তি": "full", "আছে": "hai", "আছে কি|পাওয়া যাবে": "hai kya",
    "নম্বর": "number", "মালিক|বাবু নেই": "owner", "এখন": "abhi", "দাম|রেট": "rate", "কত": "kitne ka",
    "সাইজ|মাপ": "size", "কোন|কোনটা": "kaunsa", "ব্যস|এইটুকুই|আর কিছু না|এতটুকুই": "bas itna",
    "আগের বার|গতবার|গত বার|লাস্ট টাইম": "pichhli baar", "মতো|মত|ততটা|যতটা": "jitna", "একটু": "thoda",
    "বেশি": "zyada", "পিস|পিসটা": "piece", "প্যাকেট|প্যাক": "packet", "বোতল": "bottle",
    "বাক্স|বক্স|কার্টন|পেটি": "box", "ডজন": "dozen", "লিটার": "litre", "এমএল|মিলি|এম এল": "ml",
    "গ্রাম": "g", "কিলো|কেজি": "kg", "প্যারাসুট|প্যারাশুট|প্যারাশ্যুট": "parachute", "সাফোলা|স্যাফোলা|সফোলা": "saffola",
    "লিভন|লিভোন": "livon", "সেট ওয়েট|সেটওয়েট": "setwet", "নিহার": "nihar", "গোল্ড": "gold",
    "অ্যাক্টিভ|একটিভ": "active", "ওটস": "oats", "মশলা|মসলা": "masala", "হানি|মধু": "honey",
    "পিনাট বাটার": "peanutbutter", "সিরাম": "serum", "জেল": "gel", "ডিও|ডিওডোরেন্ট|স্প্রে": "deo",
    "ক্রিম": "cream", "জেসমিন|জুঁই": "jasmine", "অ্যালোভেরা|অ্যালো ভেরা": "aloe", "নারকেল তেল|নারকেল": "coconut",
    "অ্যাডভান্সড": "advansed", "ছোট": "chhota", "বড়": "bada", "টায়|টার সময়": "baje", "সন্ধ্যা|সন্ধ্যায়|বিকেলে": "shaam",
    "সকাল|সকালে": "subah", "কাল|আগামীকাল": "kal", "পরের সপ্তাহে|সামনের সপ্তাহে": "next week", "=কে": "kaun",
    "রোবট": "robot", "বুঝতে পারিনি|আবার বলুন": "repeat", "কনফার্ম": "confirm", "অর্ডার": "order",
    "আর|এবং|আরও": "aur", "ইংলিশ|ইংরেজি": "english", "হিন্দি": "hindi", "বাংলা": "bangla", "ডাবর": "dabur",
    "বাজাজ": "bajaj", "ইমামি": "emami", "পতঞ্জলি": "patanjali", "ফরচুন": "fortune",
    "=এক|=একটা": "ek", "দুই|দুটো|=দু": "2", "তিন|তিনটে": "3", "চার|চারটে": "4", "পাঁচ|পাঁচটা": "5",
    "ছয়|ছটা": "6", "সাত|সাতটা": "7", "আট|আটটা": "8", "নয়টা": "9", "দশ|দশটা": "10", "এগারো": "11",
    "বারো": "12", "পনেরো": "15", "পঁচিশ": "25", "কুড়ি|বিশ": "20", "তিরিশ": "30", "পঞ্চাশ": "50", "একশো": "100",
},
"or": {
    "ହଁ|ହଁ ଜୀ|ହଉ": "haan", "ଠିକ୍ ଅଛି|ଠିକ ଅଛି|ଓକେ|ଆଚ୍ଛା": "theek hai", "ନା|ନାହିଁ": "nahi",
    "ଦରକାର ନାହିଁ|ଲୋଡ଼ା ନାହିଁ|ଚାହୁଁନି": "nahi chahiye", "ପଠାନ୍ତୁ|ପଠାଇ ଦିଅନ୍ତୁ|ଦିଅନ୍ତୁ|ପଠାଇଦିଅ": "bhej do",
    "ବ୍ୟସ୍ତ|ବିଜି": "busy", "ପରେ|ପରେ କଲ": "baad mein", "ଫୋନ୍ କରନ୍ତୁ|କଲ୍ କରନ୍ତୁ|ଫୋନ କରନ୍ତୁ": "call karna",
    "ଫୋନ୍ କରନ୍ତୁ ନାହିଁ|କଲ୍ କରନ୍ତୁ ନାହିଁ|ଫୋନ୍ କରିବେ ନାହିଁ": "call mat karna", "ପୁଣି": "dobara",
    "ଫୋନ୍|ଫୋନ|କଲ୍|କଲ": "call", "ମଣିଷ|ବ୍ୟକ୍ତି|ଲୋକ": "insaan", "ମ୍ୟାନେଜର": "manager",
    "ରିପ୍ରେଜେଣ୍ଟେଟିଭ|ସେଲସମ୍ୟାନ|ସେଲ୍ସ ରେପ": "representative", "ଅଭିଯୋଗ|କମ୍ପ୍ଲେନ": "complaint", "କମ୍|କମ": "kam",
    "ଆସିଲା|ଆସିଥିଲା": "aaya", "ଭୁଲ|ରଙ୍ଗ": "galat", "ନଷ୍ଟ|ଭଙ୍ଗା|ଡ୍ୟାମେଜ|ଲିକ୍": "damaged",
    "ଡିସକାଉଣ୍ଟ|ରିହାତି": "discount", "ସ୍କିମ୍|ସ୍କିମ": "scheme", "ଅଫର": "offer", "ଶସ୍ତା": "sasta",
    "ଷ୍ଟକ୍|ଷ୍ଟକ": "stock", "ଫୁଲ୍|ଭର୍ତ୍ତି": "full", "ଅଛି": "hai", "ଅଛି କି|ମିଳିବ କି": "hai kya", "ନମ୍ବର": "number",
    "ମାଲିକ": "owner", "ଏବେ": "abhi", "ଦାମ|ରେଟ୍": "rate", "କେତେ": "kitne ka", "ସାଇଜ୍|ସାଇଜ": "size",
    "କେଉଁ|କେଉଁଟା": "kaunsa", "ବାସ୍|ଏତିକି|ଆଉ କିଛି ନାହିଁ": "bas itna", "ଗତ ଥର|ଆଗ ଥର|ଲାଷ୍ଟ ଟାଇମ": "pichhli baar",
    "ପରି|ସେତିକି|ଯେତିକି": "jitna", "ଟିକେ": "thoda", "ବେଶୀ|ଅଧିକ": "zyada", "ପିସ୍|ପିସ": "piece",
    "ପ୍ୟାକେଟ୍|ପ୍ୟାକେଟ|ପ୍ୟାକ୍": "packet", "ବୋତଲ": "bottle", "ବାକ୍ସ|ବକ୍ସ|କାର୍ଟନ": "box", "ଡଜନ୍|ଡଜନ": "dozen",
    "ଲିଟର": "litre", "ଏମଏଲ|ମିଲି": "ml", "ଗ୍ରାମ": "g", "କିଲୋ": "kg", "ପାରାସୁଟ|ପାରାଚୁଟ|ପ୍ୟାରାସୁଟ|ପାରାଶୁଟ": "parachute",
    "ସଫୋଲା|ସାଫୋଲା": "saffola", "ଲିଭନ୍|ଲିଭନ": "livon", "ସେଟ୍ ୱେଟ୍|ସେଟ ୱେଟ": "setwet", "ନିହାର": "nihar",
    "ଗୋଲ୍ଡ": "gold", "ଆକ୍ଟିଭ": "active", "ଓଟସ୍|ଓଟସ": "oats", "ମସଲା": "masala", "ହନି|ମହୁ": "honey",
    "ପିନଟ ବଟର": "peanutbutter", "ସିରମ୍|ସିରମ": "serum", "ଜେଲ୍|ଜେଲ": "gel", "ଡିଓ|ଡିଓଡୋରାଣ୍ଟ|ସ୍ପ୍ରେ": "deo",
    "କ୍ରିମ୍|କ୍ରିମ": "cream", "ଜାସମିନ୍|ମଲ୍ଲୀ": "jasmine", "ଆଲୋଭେରା": "aloe", "ନଡ଼ିଆ ତେଲ|ନଡ଼ିଆ": "coconut",
    "ଆଡଭାନ୍ସଡ": "advansed", "ଛୋଟ": "chhota", "ବଡ଼|ବଡ": "bada", "ଟାରେ": "baje", "ସନ୍ଧ୍ୟା|ସନ୍ଧ୍ୟାରେ": "shaam",
    "ସକାଳ|ସକାଳେ": "subah", "କାଲି": "kal", "ଆସନ୍ତା ସପ୍ତାହ|ଆସନ୍ତା ସପ୍ତାହରେ": "next week", "କିଏ": "kaun",
    "ରୋବଟ": "robot", "ବୁଝିପାରିଲି ନାହିଁ|ପୁଣି କୁହନ୍ତୁ": "repeat", "କନଫର୍ମ": "confirm", "ଅର୍ଡର": "order",
    "ଆଉ|ଏବଂ|ଓ": "aur", "ଇଂରାଜୀ|ଇଂଲିଶ": "english", "ହିନ୍ଦୀ": "hindi", "ଓଡ଼ିଆ": "odia", "ଡାବର": "dabur",
    "ବଜାଜ": "bajaj", "ଇମାମି": "emami", "ପତଞ୍ଜଳି": "patanjali", "ଫର୍ଚୁନ": "fortune",
    "=ଏକ|=ଗୋଟିଏ": "ek", "ଦୁଇ|ଦୁଇଟା": "2", "ତିନି": "3", "ଚାରି": "4", "ପାଞ୍ଚ": "5", "=ଛଅ": "6", "=ସାତ": "7",
    "=ଆଠ": "8", "=ନଅ": "9", "=ଦଶ": "10", "ଏଗାର": "11", "=ବାର": "12", "ପନ୍ଦର": "15", "ପଚିଶି": "25",
    "କୋଡ଼ିଏ": "20", "ତିରିଶି": "30", "ପଚାଶ": "50", "ଶହେ": "100",
},
"as": {
    "হয়|হয়|হয় হয়|হ'ব": "haan", "ঠিক আছে|বাৰু|ওকে|হ'ব দিয়ক": "theek hai", "নহয়|নাই|নালাগে": "nahi",
    "নালাগে|দৰকাৰ নাই|নেলাগে": "nahi chahiye", "পঠিয়াই দিয়ক|পঠিয়াওক|দিয়ক|পঠাব": "bhej do",
    "ব্যস্ত|বিজী": "busy", "পিছত|পাছত": "baad mein", "ফোন কৰিব|কল কৰিব|ফোন কৰক": "call karna",
    "ফোন নকৰিব|কল নকৰিব|ফোন নকৰে যেন": "call mat karna", "আকৌ|পুনৰ": "dobara", "ফোন|কল": "call",
    "মানুহ|ব্যক্তি|লোক": "insaan", "মেনেজাৰ": "manager", "ৰিপ্ৰেজেণ্টেটিভ|ছেলছমেন|চেলছমেন": "representative",
    "অভিযোগ|কমপ্লেইন": "complaint", "কম": "kam", "আহিছিল|আহিল": "aaya", "ভুল|ৰং": "galat",
    "বেয়া|ভঙা|ডেমেজ|লিক": "damaged", "ডিছকাউণ্ট|ৰেহাই": "discount", "স্কীম|স্কিম": "scheme", "অফাৰ": "offer",
    "সস্তা": "sasta", "ষ্টক|স্টক": "stock", "ফুল|ভৰ্তি": "full", "আছে": "hai", "আছে নে|পোৱা যাব নে": "hai kya",
    "নম্বৰ": "number", "মালিক": "owner", "এতিয়া": "abhi", "দাম|ৰেট": "rate", "কিমান": "kitne ka",
    "চাইজ|ছাইজ": "size", "কোনটো|কোনবোৰ": "kaunsa", "বাছ|ইমানেই|আৰু একো নালাগে": "bas itna",
    "আগৰ বাৰ|যোৱাবাৰ|যোৱা বাৰ|লাষ্ট টাইম": "pichhli baar", "দৰে|সিমান|যিমান": "jitna", "অলপ": "thoda",
    "বেছি": "zyada", "পিচ|পিছ": "piece", "পেকেট|পেক": "packet", "বটল|বোতল": "bottle",
    "বাকচ|বাকছ|কাৰ্টন": "box", "ডজন": "dozen", "লিটাৰ|লিটার": "litre", "এমএল|মিলি": "ml", "গ্ৰাম": "g",
    "কিলো": "kg", "পেৰাচুট|পেৰাছুট|পাৰাচুট|পেৰাশ্বুট": "parachute", "চাফোলা|ছাফোলা|সাফোলা": "saffola",
    "লিভন": "livon", "চেট ৱেট|ছেট ৱেট|চেটৱেট": "setwet", "নিহাৰ": "nihar", "গোল্ড": "gold", "এক্টিভ": "active",
    "অ'টছ|ওটছ|ওটস": "oats", "মছলা|মচলা": "masala", "হানী|মৌ": "honey", "পিনাট বাটাৰ": "peanutbutter",
    "চিৰাম|ছিৰাম": "serum", "জেল": "gel", "ডিঅ'|ডিঅ|ডিও": "deo", "ক্ৰীম": "cream", "জেছমিন|জেচমিন": "jasmine",
    "এলোভেৰা": "aloe", "নাৰিকল তেল|নাৰিকল": "coconut", "এডভান্সড": "advansed", "সৰু": "chhota", "ডাঙৰ": "bada",
    "বজাত|বজাৰ পিছত|বজাত কল": "baje", "সন্ধিয়া|গধূলি": "shaam", "পুৱা": "subah", "কাইলৈ": "kal",
    "অহা সপ্তাহত|অহা সপ্তাহ": "next week", "কোন": "kaun", "ৰ'বট|ৰবট": "robot", "বুজি নাপালো|আকৌ কওক": "repeat",
    "কনফাৰ্ম": "confirm", "অৰ্ডাৰ": "order", "আৰু|লগতে": "aur", "ইংৰাজী|ইংলিচ": "english", "হিন্দী": "hindi",
    "অসমীয়া": "assamese", "ডাবৰ": "dabur", "বাজাজ": "bajaj", "ইমামী": "emami", "পতঞ্জলি": "patanjali",
    "=এক|=এটা": "ek", "দুই|দুটা": "2", "তিনি|তিনিটা": "3", "চাৰি|চাৰিটা": "4", "পাঁচ|পাঁচটা": "5",
    "ছয়|ছটা": "6", "সাত|সাতটা": "7", "আঠ|আঠটা": "8", "ন টা|নটা": "9", "দহ|দহটা": "10", "এঘাৰ": "11",
    "বাৰ টা|বাৰটা": "12", "পোন্ধৰ": "15", "পঁচিশ": "25", "বিশ": "20", "ত্ৰিশ": "30", "পঞ্চাশ": "50", "এশ": "100",
},
}

# Romanised ("Tanglish", "Benglish", ...) everyday words, used when speech arrives in Latin script.
LATIN = {
    "ta": {"aama": "haan", "aamaa": "haan", "aamam": "haan", "seri": "theek hai", "sari": "theek hai",
           "illa": "nahi", "illai": "nahi", "vendam": "nahi chahiye", "venam": "nahi chahiye",
           "vendaam": "nahi chahiye", "anuppunga": "bhej do", "podunga": "bhej do", "kudunga": "bhej do"},
    "te": {"avunu": "haan", "sare": "theek hai", "ledu": "nahi", "vaddu": "nahi chahiye",
           "pampandi": "bhej do", "ivvandi": "bhej do"},
    "kn": {"houdu": "haan", "haudu": "haan", "sari": "theek hai", "illa": "nahi", "beda": "nahi chahiye",
           "kalisi": "bhej do", "kodi": "bhej do"},
    "ml": {"athe": "haan", "ate": "haan", "shari": "theek hai", "sheri": "theek hai", "illa": "nahi",
           "venda": "nahi chahiye", "ayakku": "bhej do", "tharu": "bhej do"},
    "mr": {"ho": "haan", "hoy": "haan", "nako": "nahi chahiye", "pathva": "bhej do", "dya": "bhej do"},
    "gu": {"barabar": "theek hai", "mokalo": "bhej do", "aapo": "bhej do", "nathi": "nahi"},
    "bn": {"hya": "haan", "hyan": "haan", "thik ache": "theek hai", "pathan": "bhej do", "lagbe na": "nahi chahiye"},
    "or": {"hau": "haan", "thik achi": "theek hai", "pathantu": "bhej do", "darkar nahi": "nahi chahiye"},
    "as": {"hoi": "haan", "nohoi": "nahi", "thik ase": "theek hai", "pothiyai diok": "bhej do", "nalage": "nahi chahiye"},
}

_COMPILED: dict[str, tuple[re.Pattern, dict]] = {}


def _compile(lang: str):
    if lang in _COMPILED:
        return _COMPILED[lang]
    entries: dict[str, tuple[str, bool]] = {}
    for natives, canon in LEX.get(lang, {}).items():
        for nat in natives.split("|"):
            exact = nat.startswith("=")
            nat = nat.lstrip("=").strip()
            if not nat:
                continue
            key = re.sub(r"\s+", " ", romanize(nat)).strip()
            if not key:
                continue
            stem = not exact and len(key.replace(" ", "")) >= 5
            # keep the most specific mapping if two spellings romanise identically
            if key not in entries or len(canon) > len(entries[key][0]):
                entries[key] = (canon, stem)
    for latin, canon in LATIN.get(lang, {}).items():
        entries.setdefault(latin, (canon, False))
    keys = sorted(entries, key=len, reverse=True)
    parts = []
    for k in keys:
        _, stem = entries[k]
        esc = re.escape(k).replace(r"\ ", r"\s+")
        tail = r"[\w]*" if stem else r"(?![\w])"
        parts.append(r"(?<![\w])" + esc + tail)
    pat = re.compile("|".join(parts)) if parts else re.compile(r"(?!x)x")
    lookup = {k: v[0] for k, v in entries.items()}
    _COMPILED[lang] = (pat, lookup, keys)
    return _COMPILED[lang]


def _apply_lexicon(rom: str, lang: str) -> str:
    pat, lookup, keys = _compile(lang)

    def rep(m):
        s = re.sub(r"\s+", " ", m.group(0))
        for k in keys:  # longest key that prefixes the match
            if s == k or s.startswith(k):
                return f" {lookup[k]} "
        return s
    return pat.sub(rep, rom)


BRAND_FUZZ = {"parachute": "parachute", "parachoot": "parachute", "saffola": "saffola", "safola": "saffola",
              "livon": "livon", "nihar": "nihar", "setwet": "setwet"}


def _fuzzy_brands(rom: str) -> str:
    out = []
    for tok in rom.split():
        if len(tok) >= 5 and not tok.isdigit():
            m = difflib.get_close_matches(tok, BRAND_FUZZ, n=1, cutoff=0.78)
            if m:
                out.append(BRAND_FUZZ[m[0]])
                continue
        out.append(tok)
    return " ".join(out)


def normalize_indic(text: str, lang_hint: str | None = None) -> tuple[str, str | None]:
    """Return (canonical roman text, detected language code) for any non-Devanagari Indic input.
    Devanagari is left to the Hindi pipeline unless the session language is Marathi."""
    sc = script_of(text)
    if sc in BLOCKS:
        lang = sc
        if sc == "bn" and (lang_hint == "as" or has_assamese_letters(text)):
            lang = "as"
        rom = romanize(text)
        rom = _apply_lexicon(rom, lang)
        return _fuzzy_brands(re.sub(r"\s+", " ", rom).strip()), lang
    if sc == "deva" and lang_hint == "mr":
        rom = romanize(text)
        rom = _apply_lexicon(rom, "mr")
        return re.sub(r"\s+", " ", rom).strip(), "mr"
    if sc == "latin" and lang_hint in LATIN:
        rom = _apply_lexicon(text.lower(), lang_hint)
        return re.sub(r"\s+", " ", rom).strip(), None
    return text, None


LANGUAGE_WORDS = {"english": "en", "hindi": "hi", "tamil": "ta", "telugu": "te", "kannada": "kn",
                  "malayalam": "ml", "marathi": "mr", "gujarati": "gu", "bangla": "bn", "bengali": "bn",
                  "odia": "or", "oriya": "or", "assamese": "as"}
