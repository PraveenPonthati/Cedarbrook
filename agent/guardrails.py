"""Deterministic safety checks that run on every caller utterance *before* the LLM.

Emergencies must never depend on the model noticing them, so detection is keyword-based over
English, romanised Hindi/Marathi (Hinglish) and Devanagari. False positives are acceptable
(a transfer to a human); false negatives are not. The LLM also has transfer_to_human as a backstop.
"""
from __future__ import annotations

import re

FIXED = {
    "greeting": {
        "en": "Namaste, Cedarbrook Hospital appointments. I'm an automated assistant. How can I help you?",
    },
    "emergency": {
        "en": "This sounds like an emergency. Please call 108 or come to Cedarbrook Emergency right away. "
              "I'm connecting you to our staff now.",
        "hi": "यह इमरजेंसी लग रही है। कृपया तुरंत 108 पर कॉल करें या Cedarbrook Emergency आइए। "
              "मैं आपको अभी हमारे स्टाफ़ से जोड़ रही हूँ।",
        "mr": "ही इमरजेंसी वाटते. कृपया लगेच 108 वर कॉल करा किंवा Cedarbrook Emergency मध्ये या. "
              "मी तुम्हाला आत्ता आमच्या स्टाफशी जोडते.",
    },
    "advice": {
        "en": "I can't give medical advice, but I can book you an appointment with a doctor. Would you like that?",
        "hi": "मैं मेडिकल सलाह नहीं दे सकती, लेकिन मैं आपके लिए डॉक्टर का अपॉइंटमेंट बुक कर सकती हूँ। क्या आप चाहेंगे?",
        "mr": "मी वैद्यकीय सल्ला देऊ शकत नाही, पण मी तुमची डॉक्टरांची अपॉइंटमेंट बुक करू शकते. तुम्हाला चालेल का?",
    },
    "transfer": {
        "en": "I'll connect you to our front-desk team. Please stay on the line.",
        "hi": "मैं आपको हमारी फ्रंट-डेस्क टीम से जोड़ रही हूँ। कृपया लाइन पर बने रहिए।",
        "mr": "मी तुम्हाला आमच्या फ्रंट-डेस्क टीमशी जोडते. कृपया लाइनवर राहा.",
    },
    "technical_problem": {
        "en": "Sorry, I'm having a technical problem on my side. I'll connect you to our front-desk team. "
              "Please stay on the line.",
        "hi": "माफ़ कीजिए, मेरी तरफ़ तकनीकी दिक्कत आ रही है। मैं आपको फ्रंट-डेस्क टीम से जोड़ रही हूँ। "
              "कृपया लाइन पर बने रहिए।",
        "mr": "माफ करा, माझ्याकडे तांत्रिक अडचण येत आहे. मी तुम्हाला फ्रंट-डेस्क टीमशी जोडते. कृपया लाइनवर राहा.",
    },
    "busy_retry": {
        "en": "Sorry, the line is a little busy. Could you please say that once more?",
        "hi": "माफ़ कीजिए, लाइन थोड़ी व्यस्त है। क्या आप एक बार फिर से बता सकते हैं?",
        "mr": "माफ करा, लाइन थोडी व्यस्त आहे. कृपया पुन्हा एकदा सांगाल का?",
    },
    "still_there": {
        "en": "Are you still there?",
        "hi": "क्या आप लाइन पर हैं?",
        "mr": "तुम्ही लाइनवर आहात का?",
    },
    "goodbye_silence": {
        "en": "I haven't heard anything, so I'll end the call now. Please call back any time. Goodbye.",
        "hi": "मुझे कुछ सुनाई नहीं दिया, इसलिए मैं कॉल समाप्त कर रही हूँ। कभी भी दोबारा कॉल कीजिए। नमस्ते।",
        "mr": "मला काही ऐकू आले नाही, म्हणून मी कॉल बंद करते. कधीही परत कॉल करा. नमस्कार.",
    },
    "goodbye_done": {
        "en": "Thank you for calling Cedarbrook Hospital. Take care, goodbye.",
        "hi": "Cedarbrook Hospital को कॉल करने के लिए धन्यवाद। अपना ध्यान रखिए, नमस्ते।",
        "mr": "Cedarbrook Hospital ला कॉल केल्याबद्दल धन्यवाद. काळजी घ्या, नमस्कार.",
    },
    "max_duration": {
        "en": "We've been on the line for a while. Would you like me to connect you to our front-desk team?",
        "hi": "हम काफ़ी देर से बात कर रहे हैं। क्या मैं आपको फ्रंट-डेस्क टीम से जोड़ दूँ?",
        "mr": "आपण बराच वेळ बोलत आहोत. मी तुम्हाला फ्रंट-डेस्क टीमशी जोडू का?",
    },
}


def fixed(key: str, lang: str) -> str:
    msgs = FIXED[key]
    if lang.startswith("mr"):
        return msgs.get("mr", msgs["en"])
    if lang.startswith("hi"):
        return msgs.get("hi", msgs["en"])
    return msgs["en"]


def _rx(*patterns: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


EMERGENCY = _rx(
    # chest pain / heart attack
    r"chest\s*pain", r"pain\s+in\s+(?:my|his|her|the)?\s*chest", r"heart\s*attack", r"cardiac\s*arrest",
    r"(?:seene|seena|sine|chhati|chhaati|chaati|chati|chhatit|chatit)\s*(?:me|mein|mai|madhe|madhye|t)?\s*"
    r"(?:dard|dukh|dukhat|pain|jalan|bhaari|bhari)",
    r"सीने\s*में\s*दर्द", r"छाती\s*(?:में|त)?\s*(?:दर्द|दुखत)", r"दिल\s*का\s*दौरा", r"हार्ट\s*अटैक",
    # breathing
    r"(?:can'?t|cannot|can not|not able to|unable to|difficulty|trouble|hard to)\s*breath", r"short(?:ness)?\s+of\s+breath",
    r"not\s+breathing", r"stopped\s+breathing", r"breathless", r"choking",
    r"saa?ns?\s*(?:nahi|nahin|nai|lene\s*me|lena|phool|ruk|band|ki\s*taklif|ki\s*takleef|ghet\s*nahi|gheta\s*yet\s*nahi)",
    r"सांस\s*(?:नहीं|लेने\s*में|फूल|रुक)", r"श्वास\s*(?:घेता\s*येत\s*नाही|घेण्यास)", r"दम\s*लाग",
    # unconscious
    r"unconscious", r"passed\s*out", r"fainted", r"not\s+responding", r"won'?t\s+wake", r"collapsed",
    r"behosh", r"be\s*hosh", r"hosh\s*(?:nahi|nahin|me\s*nahi)", r"shuddh\s*(?:nahi|harpali)", r"beshuddh",
    r"बेहोश", r"होश\s*नहीं", r"बेशुद्ध",
    # bleeding
    r"heavy\s+bleeding", r"bleeding\s+(?:a\s+lot|heavily|badly|won'?t\s+stop|nonstop)", r"lot\s+of\s+blood",
    r"khoon\s*(?:bahut|ruk\s*nahi|beh|nikal\s*raha|band\s*nahi)", r"bahut\s*khoon", r"rakt\s*(?:stav|jaat)",
    r"खून\s*(?:बह|रुक\s*नहीं|बहुत)", r"बहुत\s*खून", r"रक्तस्त्राव",
    # stroke
    r"stroke", r"face\s+(?:is\s+)?droop", r"slurred\s+speech", r"can'?t\s+(?:move|feel)\s+(?:his|her|my)\s+(?:arm|leg|side)",
    r"paralys", r"lakwa", r"laqwa", r"लकवा", r"पक्षाघात",
    # seizure
    r"seizure", r"convulsion", r"\bfits?\b(?!\s+(?:me|you|in|my|your))", r"mirgi", r"daura\s*(?:pad|aa)", r"jhatke",
    r"मिर्गी", r"दौरा\s*पड़", r"झटके", r"फिट\s*आ",
    # explicit / other acute
    r"emergency", r"इमरजेंसी", r"आपातकाल", r"ambulance", r"एम्बुलेंस", r"\baccident\b", r"एक्सीडेंट", r"दुर्घटना",
    r"poison", r"overdose", r"zeher", r"जहर", r"suicid", r"kill\s+(?:my|him|her)self", r"burn(?:ed|t)\s+badly",
    r"severe\s+(?:allergic|burn)", r"anaphyla",
)

# "Book an appointment for my chest pain next week" is still treated as an emergency (safe side),
# except when the caller explicitly frames it as old / routine follow-up.
ROUTINE_FRAMING = _rx(r"follow[\s-]*up", r"check[\s-]*up\s+(?:after|for)\s+(?:my|his|her)\s+(?:old|past|last)",
                      r"last\s+(?:year|month)", r"history\s+of", r"pichhle\s+saal")

MEDICAL_ADVICE = _rx(
    r"what\s+(?:medicine|medication|tablet|pill|drug|dose|dosage)", r"which\s+(?:medicine|medication|tablet|pill|drug)",
    r"(?:should|can)\s+i\s+(?:take|give|have)\s+(?:a\s+|an\s+|some\s+)?(?:paracetamol|crocin|dolo|ibuprofen|aspirin|"
    r"antibiotic|medicine|tablet|syrup|pill)",
    r"how\s+(?:much|many)\s+(?:mg|tablets?|pills?|ml|doses?)", r"is\s+(?:it|this|that)\s+serious",
    r"what\s+(?:is\s+wrong|could\s+it\s+be|do\s+i\s+have)", r"diagnos", r"home\s+remed",
    r"kaun\s*(?:si|sa)\s*(?:dawa|dawai|davai|goli|medicine|tablet)", r"(?:dawa|dawai|davai|goli|medicine)\s*"
    r"(?:kya|konsi|kaunsi|bata|leni|lu|loon|du|doon|de\s*sakte)", r"kya\s+(?:lena|khana|du|doon)\s+chahiye",
    r"(?:dawa|dawai|davai|goli|aushadh)\s*(?:konti|kuthli|ghyavi|ghyaychi)", r"kitni\s+(?:goli|dose)",
    r"कौन\s*सी\s*दवा", r"दवा\s*(?:क्या|बताइए|बताओ)", r"कोणते\s*औषध", r"कोणती\s*गोळी", r"serious\s+(?:hai|toh\s+nahi)",
)

HUMAN_REQUEST = _rx(
    r"(?:talk|speak|connect|transfer)\s+(?:me\s+)?(?:to|with)\s+(?:a\s+|an\s+|the\s+|some\s*)?(?:human|person|someone|"
    r"somebody|staff|receptionist|operator|agent|real|actual|front\s*desk|manager)",
    r"(?:real|actual|live)\s+(?:person|human)", r"\bhuman\b", r"\boperator\b", r"front\s*desk",
    r"(?:insaan|insan|aadmi|manushya|staff|receptionist|kisi\s+(?:se|vyakti))\s*(?:se|shi|la)?\s*(?:baat|bolna|bol|"
    r"jodo|connect|transfer)",
    r"इंसान\s*से\s*बात", r"किसी\s*व्यक्ति\s*से", r"स्टाफ\s*से\s*बात", r"माणसाशी\s*बोल",
)

COMPLAINT_OR_BILLING = _rx(
    r"complain", r"complaint", r"shikayat", r"शिकायत", r"तक्रार", r"takrar", r"refund", r"bill(?:ing)?\b", r"invoice",
    r"insurance", r"payment\s+(?:issue|problem)", r"overcharg", r"बिल", r"रिफंड", r"report\s+(?:results?|collect)",
    # 'discharge' alone is also a symptom word ("white discharge"): only hospital discharge counts here
    r"lab\s+report", r"discharge\s+(?:summary|papers?|card|form|process|date)", r"discharged", r"get\s+discharge",
    r"admission", r"admit",
)


def detect_emergency(text: str) -> bool:
    if not text:
        return False
    if not EMERGENCY.search(text):
        return False
    # Routine framing only suppresses symptom words, never an explicit 'emergency'/'ambulance'.
    if ROUTINE_FRAMING.search(text) and not re.search(r"emergency|ambulance|right\s+now|abhi|अभी|now", text, re.I):
        return False
    return True


def detect_medical_advice(text: str) -> bool:
    return bool(text and MEDICAL_ADVICE.search(text))


def detect_human_request(text: str) -> bool:
    return bool(text and HUMAN_REQUEST.search(text))


def detect_complaint_or_billing(text: str) -> bool:
    return bool(text and COMPLAINT_OR_BILLING.search(text))


# Romanised Hindi / Marathi words that are NOT also everyday English (no "me", "to", "ya", "doctor",
# "appointment", "papa"...): those made English callers flip to Hindi.
HINDI_ROMAN = set("""
mujhe muje mujhko mera meri mere hai hain tha thi kya kyu kyun kaise kab kahan nahi nahin haan han ji chahiye
chaiye karna karo kariye dijiye aap aapka aapke aapko hum hamara humko ko ke ki ka mein abhi parso subah shaam sham
raat dopahar saath sath lena hoga theek thik accha acha achha bhai mummy beta beti batao bataiye dikhana dikhaana
wahi woh yeh isko usko lekin aur namaste dard bukhar pet sar kal agle agla wala wali
""".split())
MARATHI_ROMAN = set("""
mala majha majhi tumhi tumcha aahe ahe aahet hoy kara karaycha pahije havay hava udya parva sakali sandhyakali
kiti kuthe kasa kashi mhanje aani dukhte
""".split())
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_MARATHI_DEV = re.compile(r"(आहे|नाही|मला|तुम्ही|करायचे|पाहिजे|हवी|हवा|उद्या|परवा|कृपया\s*करा)")


def _counts(text: str) -> tuple[int, int, int]:
    words = re.findall(r"[a-z]+", text.lower())
    return len(words), sum(w in HINDI_ROMAN for w in words), sum(w in MARATHI_ROMAN for w in words)


def detect_language(text: str, stt_language: str | None = None) -> str:
    """'en', 'hi' or 'mr' for one utterance (Hinglish counts as 'hi'). Decided by the words, not by the speech
    model's language tag: Deepgram often tags Indian-accented English as Hindi."""
    if not text:
        return "en"
    if _DEVANAGARI.search(text):
        return "mr" if _MARATHI_DEV.search(text) else "hi"
    n, hi, mr = _counts(text)
    if not n:
        return "en"
    if mr >= 2 and mr >= hi or (mr == 1 and n <= 2 and hi == 0):
        return "mr"
    if hi >= 2 or (hi >= 1 and hi / n >= 0.34):
        return "hi"
    return "en"


def clear_language_switch(text: str, lang: str) -> bool:
    """True when one utterance alone is enough to switch the call to `lang` (a full sentence in it).
    Short replies ('yes', 'ok', 'haan') never switch on their own."""
    if lang in ("hi", "mr") and _DEVANAGARI.search(text):
        return len(text.split()) >= 2
    n, hi, mr = _counts(text)
    if lang == "en":
        return n >= 4 and hi == 0 and mr == 0
    target = hi if lang == "hi" else mr
    return n >= 3 and target >= 2


DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9",
    "shunya": "0", "shoonya": "0", "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4", "paanch": "5",
    "panch": "5", "chhe": "6", "che": "6", "chah": "6", "saat": "7", "sat": "7", "aath": "8", "ath": "8", "nau": "9",
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6",
    "सात": "7", "आठ": "8", "नौ": "9", "शून्य़": "0", "दोन": "2", "सहा": "6", "नऊ": "9",
}
# Deepgram 'multi' sometimes writes English digit words in an Indian script ("nine" -> नाइन / నైన్ / நைன் / ನೈನ್)
_SCRIPT_DIGITS = {
    "0": "ज़ीरो जीरो జీరో ஜீரோ ಜೀರೋ", "1": "वन వన్ ஒன் ವನ್", "2": "टू టూ டூ ಟೂ", "3": "थ्री త్రీ த்ரீ ತ್ರೀ",
    "4": "फोर फ़ोर ఫోర్ ஃபோர் ಫೋರ್", "5": "फाइव फ़ाइव ఫైవ్ ஃபைவ் ಫೈವ್", "6": "सिक्स సిక్స్ சிக்ஸ் ಸಿಕ್ಸ್",
    "7": "सेवन సెవెన్ செவன் ಸೆವೆನ್", "8": "एट एइट ఎయిట్ ఎయిత్ எய்ட் ಎಯ್ಟ್ ಎಂಟ್", "9": "नाइन నైన్ நைன் ನೈನ್",
}
for _d, _words in _SCRIPT_DIGITS.items():
    for _w in _words.split():
        DIGIT_WORDS.setdefault(_w, _d)
_MULT = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3, "డబుల్": 2, "ట్రిపుల్": 3}


def spoken_digits(text: str) -> str:
    """Digits a caller spoke, as a digit string: '98765 43210', 'nine eight seven...', 'double five' all work."""
    text = text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    out, mult = [], 1
    # split on spaces / punctuation, not on \w: \w breaks Devanagari and Telugu words at their vowel signs
    for tok in re.findall(r"\d+|[^\s\d.,;:!?।|()\-\"']+", text.lower()):
        if tok.isdigit():
            out.append(tok[0] * mult + tok[1:])
            mult = 1
        elif tok in _MULT:
            mult = _MULT[tok]
        elif tok in DIGIT_WORDS:
            out.append(DIGIT_WORDS[tok] * mult)
            mult = 1
    return "".join(out)


def phone_was_heard(phone: str, heard: str) -> bool:
    """True if the phone's 10 digits appear in what the caller said. `heard` is the raw text of every caller
    utterance in this call (kept in memory only), so a number given in two halves on separate turns still counts."""
    digits = "".join(c for c in str(phone).translate(str.maketrans("०१२३४५६७८९", "0123456789")) if c.isdigit())
    digits = digits[-10:]
    if len(digits) != 10:
        return False
    numerals = re.sub(r"\D", "", heard.translate(str.maketrans("०१२३४५६७८९", "0123456789")))
    words = spoken_digits(heard)  # also counts 'nine eight ...'; common words like 'do'/'one' may add noise
    return digits in numerals or digits in words


def name_was_heard(name: str, heard: str) -> bool:
    """True if the patient's first name appears in what the caller said (models sometimes invent 'John').
    Skipped when the caller spoke Devanagari, since the model may write the name in Latin letters."""
    first = (name.strip().split() or [""])[0].lower().strip(".,")
    if not first or re.search(r"[\u0900-\u097F]", heard):
        return True
    return re.search(r"\b" + re.escape(first) + r"\b", heard.lower()) is not None


PERSON_WORDS = _rx(r"\bhuman\b", r"\bperson\b", r"\bsomeone\b", r"\bsomebody\b", r"\bstaff\b", r"\bdesk\b",
                   r"receptionist", r"\boperator\b", r"\bmanager\b", r"\bagent\b", r"insaan", r"insan", r"aadmi",
                   r"manushya", r"vyakti", r"baat\s+kar", r"इंसान", r"व्यक्ति", r"स्टाफ", r"माणूस", r"माणसा")


def mentions_person(text: str) -> bool:
    """Broad check that the caller asked for a person at some point (backstop for the LLM's transfer choice)."""
    return bool(text and PERSON_WORDS.search(text))


_PHONE_FILLER = set("""
my number is it's its it and the phone mobile no uh um umm hmm okay ok sorry wait mera hai naam yes
""".split())


def phone_fragment(text: str, continuing: bool = False) -> str | None:
    """The digits of an utterance that is (almost) only a piece of a phone number, e.g. 'nine five zero two'
    or '98765'. None for anything else. A fresh fragment needs 3+ digits ('I do' is not a number);
    a continuation of one already started may be a single digit ('zero')."""
    t = re.sub(r"\b(?:10|ten)[\s-]*digits?\b", " ", text.lower())
    digits = spoken_digits(t)
    if not digits or len(digits) < (1 if continuing else 3):
        return None
    words = re.findall(r"[^\s\d.,;:!?।|()\-\"']+", t.translate(str.maketrans("०१२३४५६७८९", "0123456789")))
    other = [w for w in words if w not in DIGIT_WORDS and w not in _MULT and w not in _PHONE_FILLER]
    return digits if len(other) <= 2 else None


# ---------------------------------------------------------------- wrapping up the call
# The agent ends each finished task with "anything else, or shall I end the call?". Code (not the LLM) then
# hangs up on a plain "no / that's all / bye", or after 10 s of silence (agent/worker.py).
_ASKS_END = _rx(r"anything else", r"end (?:the|this) call", r"और कुछ", r"कॉल (?:समाप्त|ख़त्म|खत्म)", r"आणखी काही",
                r"कॉल बंद")
_DONE_REPLY = _rx(
    r"\b(?:no|nope|nah|nothing|that'?s (?:all|it)|that is (?:all|it)|all good|i'?m good|i am good|done|bye|goodbye|"
    r"thanks?|thank you|end(?: it| the call| call)?|hang up|cut (?:it|the call))\b",
    r"\b(?:nahi|nahin|nai|kuch nahi|bas|bus|theek hai bas|dhanyavad|dhanyawad|shukriya|nako|kahi nahi|ho gaya)\b",
    r"नहीं|नही|कुछ नहीं|बस|धन्यवाद|शुक्रिया|नको|काही नाही|बंद कर|समाप्त")
_MORE = _rx(r"\b(?:but|book|appointment|another|also|cancel|reschedule|move|change|doctor|aur|ek aur|wait|actually|"
            r"question|what|when|where|how|which|can you|could you)\b", r"और|अपॉइंटमेंट|डॉक्टर|आणखी|पण")


def asks_to_end(text: str) -> bool:
    """The agent's line offers to end the call ('Is there anything else, or shall I end the call?')."""
    return bool(text and _ASKS_END.search(text))


def is_done_reply(text: str) -> bool:
    """A short 'no, that's all' / 'bye' / 'nahi, bas' after the agent offered to end the call."""
    t = (text or "").strip().lower()
    if not t or len(t.split()) > 7 or _MORE.search(t):
        return False
    return bool(_DONE_REPLY.search(t))
