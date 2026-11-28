"""Streaming Incremental Extractor with pure-prefix parsing, safe fuzzy guards,
multilingual/Hinglish price parsing, coordinated negation, and category-consistent validation.
"""

from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

_AGENT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _AGENT_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))

try:
    from agent.catalogue_index import (
        ALL_SIZES,
        BRAND_CATEGORIES,
        BRAND_EXCLUSIVE_CATEGORY,
        BRANDS,
        BRANDS_LOWER,
        CATEGORIES,
        CATEGORY_SIZES,
        COLOURS,
        SIZE_EXCLUSIVE_CATEGORY,
    )
    from agent.config import CORRECTION_COOLDOWN, FUZZY_MIN_LEN
    from agent.filters import FilterState, FilterValue
except (ImportError, ModuleNotFoundError):
    from catalogue_index import (
        ALL_SIZES,
        BRAND_CATEGORIES,
        BRAND_EXCLUSIVE_CATEGORY,
        BRANDS,
        BRANDS_LOWER,
        CATEGORIES,
        CATEGORY_SIZES,
        COLOURS,
        SIZE_EXCLUSIVE_CATEGORY,
    )
    from config import CORRECTION_COOLDOWN, FUZZY_MIN_LEN
    from filters import FilterState, FilterValue


def levenshtein_1(s1: str, s2: str) -> bool:
    """Return True if edit distance between s1 and s2 is <= 1."""
    if s1 == s2:
        return True
    l1, l2 = len(s1), len(s2)
    if abs(l1 - l2) > 1:
        return False
    if l1 == l2:
        return sum(1 for a, b in zip(s1, s2) if a != b) <= 1
    if l1 > l2:
        s1, s2 = s2, s1
        l1, l2 = l2, l1
    i = j = diffs = 0
    while i < l1 and j < l2:
        if s1[i] == s2[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


ENGLISH_NUMBERS: Dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

HINDI_NUMBERS: Dict[str, int] = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3,
    "chaar": 4, "char": 4, "paanch": 5, "panch": 5,
    "chhah": 6, "chhe": 6, "che": 6,
    "saat": 7, "sat": 7, "aath": 8, "ath": 8,
    "nau": 9, "das": 10,
    "gyarah": 11, "gyara": 11,
    "baarah": 12, "barah": 12,
    "terah": 13, "tera": 13,
    "chaudah": 14, "chauda": 14,
    "pandrah": 15, "pandra": 15,
    "solah": 16, "sola": 16,
    "satrah": 17, "satra": 17,
    "atharah": 18, "athara": 18,
    "unnis": 19, "unees": 19,
    "bees": 20, "tees": 30, "chaalis": 40, "pachaas": 50,
    "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    "sau": 100, "so": 100, "hazaar": 1000, "hazar": 1000,
}

HINDI_COLOURS: Set[str] = {
    "kaala", "kala", "safed", "neela", "nila", "laal", "lal",
    "hara", "peela", "pila", "bhoora", "bhura", "gulabi",
}

HINDI_FUNCTION_WORDS: Set[str] = {
    "chahiye", "milega", "dikhao", "dikhaiye", "batao", "kya", "hai",
    "mujhe", "aapke", "paas", "wala", "wali", "wale", "bhaiya",
    "saadhe", "saade", "dhai", "dhaiya", "dedh",
    "hazaar", "hazar", "sau", "andar", "upar", "zyada", "jyada", "adhik",
}

MULTI_WORD_CATEGORIES: List[Tuple[List[str], str]] = [
    (["casual", "shoes"], "sneakers"),
    (["formal", "shoes"], "sneakers"),
    (["running", "shoes"], "running shoes"),
    (["running", "sneakers"], "running shoes"),
    (["running", "shoe"], "running shoes"),
    (["jogging", "shoes"], "running shoes"),
    (["sport", "shoes"], "running shoes"),
    (["sports", "shoes"], "running shoes"),
    (["casual", "sneakers"], "sneakers"),
    (["track", "pants"], "track pants"),
    (["track", "pant"], "track pants"),
    (["hooded", "sweatshirt"], "hoodies"),
    (["pair", "of", "jeans"], "jeans"),
    (["wrist", "watch"], "watches"),
    (["wrist", "accessory"], "watches"),
    (["tee", "shirt"], "t-shirts"),
    (["tee", "shirts"], "t-shirts"),
    (["t", "shirt"], "t-shirts"),
    (["t", "shirts"], "t-shirts"),
    (["bag", "pack"], "backpacks"),
    (["bag", "packs"], "backpacks"),
    (["flip", "flops"], "sandals"),
    (["ethnic", "wear"], "kurtas"),
    (["polo", "t", "shirt"], "t-shirts"),
    (["polo", "t", "shirts"], "t-shirts"),
    (["polo", "shirt"], "t-shirts"),
    (["polo", "shirts"], "t-shirts"),
    (["polo", "tshirt"], "t-shirts"),
    (["polo", "tee"], "t-shirts"),
    (["warm", "jacket"], "jackets"),
    (["winter", "jacket"], "jackets"),
    (["denim", "jacket"], "jackets"),
    (["denim", "jackets"], "jackets"),
    (["denim", "shirt"], "shirts"),
    (["denim", "shirts"], "shirts"),
    (["denim", "jeans"], "jeans"),
    (["denim", "pant"], "jeans"),
    (["denim", "pants"], "jeans"),
    (["leather", "jacket"], "jackets"),
    (["leather", "jackets"], "jackets"),
    (["leather", "wallet"], "wallets"),
    (["leather", "wallets"], "wallets"),
    (["leather", "shoes"], "sneakers"),
    (["bomber", "jacket"], "jackets"),
    (["bomber", "jackets"], "jackets"),
    (["puffer", "jacket"], "jackets"),
    (["puffer", "jackets"], "jackets"),
    (["quilted", "jacket"], "jackets"),
    (["quilted", "jackets"], "jackets"),
    (["fleece", "hoodie"], "hoodies"),
    (["fleece", "hoodies"], "hoodies"),
    (["corduroy", "cap"], "caps"),
    (["corduroy", "caps"], "caps"),
    (["corduroy", "shirt"], "shirts"),
    (["corduroy", "shirts"], "shirts"),
    (["corduroy", "jacket"], "jackets"),
    (["corduroy", "jackets"], "jackets"),
    (["canvas", "sneakers"], "sneakers"),
    (["canvas", "sneaker"], "sneakers"),
    (["canvas", "shoes"], "sneakers"),
    (["canvas", "shoe"], "sneakers"),
    (["suede", "sneakers"], "sneakers"),
    (["suede", "sneaker"], "sneakers"),
    (["suede", "shoes"], "sneakers"),
    (["suede", "shoe"], "sneakers"),
    (["linen", "shirt"], "shirts"),
    (["linen", "shirts"], "shirts"),
    (["cotton", "kurta"], "kurtas"),
    (["cotton", "kurtas"], "kurtas"),
    (["silk", "kurta"], "kurtas"),
    (["silk", "kurtas"], "kurtas"),
    (["chikankari", "kurta"], "kurtas"),
    (["chikankari", "kurtas"], "kurtas"),
    (["shirt", "dress"], "dresses"),
    (["shirt", "dresses"], "dresses"),
    (["midi", "dress"], "dresses"),
    (["midi", "dresses"], "dresses"),
    (["card", "holder"], "wallets"),
    (["card", "holders"], "wallets"),
    (["bifold", "wallet"], "wallets"),
    (["bifold", "wallets"], "wallets"),
    (["trifold", "wallet"], "wallets"),
    (["trifold", "wallets"], "wallets"),
    (["analog", "watch"], "watches"),
    (["analog", "watches"], "watches"),
    (["digital", "watch"], "watches"),
    (["digital", "watches"], "watches"),
]

SINGLE_WORD_CATEGORIES: Dict[str, str] = {
    "sneakers": "sneakers", "sneaker": "sneakers", "kicks": "sneakers",
    "trainers": "sneakers", "trainer": "sneakers", "loafers": "sneakers",
    "cleats": "running shoes",
    "sandals": "sandals", "sandal": "sandals", "slides": "sandals",
    "floaters": "sandals", "chappal": "sandals", "chappals": "sandals",
    "slippers": "sandals", "flip-flops": "sandals", "flipflops": "sandals", "sandels": "sandals",
    "hoodies": "hoodies", "hoodie": "hoodies", "hoody": "hoodies",
    "sweatshirt": "hoodies", "sweatshirts": "hoodies", "pullover": "hoodies",
    "jackets": "jackets", "jacket": "jackets", "windbreaker": "jackets",
    "windbreakers": "jackets", "coat": "jackets", "blazer": "jackets", "outerwear": "jackets",
    "jeans": "jeans", "jean": "jeans", "denims": "jeans", "chinos": "jeans",
    "kurtas": "kurtas", "kurta": "kurtas", "kurti": "kurtas", "kurties": "kurtas",
    "dresses": "dresses", "dress": "dresses",
    "caps": "caps", "cap": "caps", "hat": "caps", "beanie": "caps",
    "backpacks": "backpacks", "backpack": "backpacks", "rucksack": "backpacks",
    "knapsack": "backpacks", "baig": "backpacks", "bag": "backpacks", "pack": "backpacks",
    "wallets": "wallets", "wallet": "wallets", "purse": "wallets",
    "watches": "watches", "watch": "watches", "wristwatch": "watches",
    "ghadi": "watches", "timepiece": "watches", "chronograph": "watches",
    "headphones": "headphones", "headphone": "headphones", "headset": "headphones",
    "earphones": "headphones", "earphone": "headphones", "earbuds": "headphones",
    "earbud": "headphones", "airpods": "headphones",
    "shirts": "shirts", "shirt": "shirts",
    "trackpants": "track pants", "joggers": "track pants", "lower": "track pants",
    "lowers": "track pants", "trousers": "track pants", "trouser": "track pants",
    "sweatpants": "track pants", "sweatpant": "track pants",
    "pajama": "track pants", "pajamas": "track pants", "bottoms": "track pants", "trackies": "track pants",
    "tshirt": "t-shirts", "tshirts": "t-shirts", "tee": "t-shirts", "tees": "t-shirts",
    "t-shirt": "t-shirts", "t-shirts": "t-shirts", "polo": "t-shirts", "polos": "t-shirts",
    "top": "t-shirts",
    "runners": "running shoes",
    "shoes": "sneakers", "shoe": "sneakers", "footwear": "sneakers",
    "pants": "track pants", "pant": "track pants",
    "joota": "sneakers", "joote": "sneakers", "juta": "sneakers", "jute": "sneakers",
}

MULTI_WORD_BRANDS: List[Tuple[List[str], str]] = [
    (["kesar", "loom"], "Kesar Loom"),
]

COMPOUND_COLOURS: List[Tuple[List[str], str]] = [
    (["navy", "blue"], "navy"),
    (["olive", "green"], "olive"),
    (["dark", "blue"], "navy"),
    (["deep", "blue"], "navy"),
    (["sky", "blue"], "blue"),
    (["light", "blue"], "blue"),
    (["dark", "grey"], "grey"),
    (["dark", "gray"], "grey"),
    (["light", "grey"], "grey"),
    (["light", "gray"], "grey"),
    (["off", "white"], "white"),
]

COLOUR_MAP: Dict[str, str] = {
    "gray": "grey", "charcoal": "grey", "slate": "grey", "ash": "grey",
    "golden": "gold", "cream": "beige", "ivory": "white", "off-white": "white", "offwhite": "white",
    "burgundy": "maroon", "wine": "maroon", "cherry": "maroon",
    "crimson": "red", "scarlet": "red", "ruby": "red",
    "mustard": "yellow", "amber": "yellow", "ochre": "yellow",
    "khaki": "tan", "camel": "brown", "coffee": "brown", "chocolate": "brown",
    "teal": "blue", "cyan": "blue", "turquoise": "blue", "sky": "blue",
    "indigo": "navy", "darkblue": "navy",
    "magenta": "pink", "rose": "pink", "peach": "pink", "salmon": "pink",
    "emerald": "green", "mint": "green", "forest": "green", "moss": "green",
    "kaala": "black", "kala": "black", "safed": "white", "neela": "blue", "nila": "blue",
    "laal": "red", "lal": "red", "hara": "green", "peela": "yellow", "pila": "yellow",
    "bhoora": "brown", "bhura": "brown", "gulabi": "pink",
}

SIZE_HOMOPHONES: Dict[str, str] = {
    "too": "2", "to": "2",
    "for": "4", "fore": "4",
    "ate": "8",
    "won": "1",
}

NEGATION_WORDS: Set[str] = {
    "not", "dont", "don't", "except", "excluding", "without", "neither", "nor", "bina"
}

SIZE_WORDS: Dict[str, str] = {
    "extra small": "XS", "extra-small": "XS", "xs": "XS",
    "small": "S", "s": "S",
    "medium": "M", "m": "M",
    "large": "L", "l": "L",
    "extra large": "XL", "extra-large": "XL", "xl": "XL",
    "double extra large": "XXL", "double xl": "XXL", "2xl": "XXL", "xxl": "XXL",
    "xxs": "XXS",
}

UNIVERSAL_CLOSURE_WORDS: Set[str] = {
    "please", "thanks", "thank", "chahiye", "milega", "dikhao", "dikhaiye", "batao", "help"
}

CLOSURE_PHRASES: List[List[str]] = [
    ["have", "it"],
    ["hai", "kya"],
    ["this", "week"],
    ["too", "flashy"],
    ["thank", "you"],
    ["if", "you"],
    ["need", "it"],
    ["want", "it"],
    ["nothing", "too"],
    ["as", "a"],
    ["for", "a"],
    ["for", "the"],
    ["for", "my"],
]

CORRECTION_SIGNALS: Set[str] = {
    "oops", "sorry", "wait", "actually", "instead", "nahi", "galti",
    "mean", "meant", "change", "rather", "matlab", "make", "badal"
}

STOPWORDS: Set[str] = {
    "i", "me", "my", "the", "a", "an", "is", "it", "in", "to", "for", "of", "and", "or",
    "do", "you", "have", "any", "can", "find", "get", "want", "need", "show", "looking",
    "something", "one", "with", "that", "this", "some", "if", "too", "also", "just",
    "like", "im", "i'm", "hey", "hi", "hello", "nothing", "your", "please", "thanks",
    "thank", "chahiye", "milega", "mil", "jayega", "kya", "aapke", "paas", "mujhe",
    "mera", "mere", "liye", "hai", "ho", "dikhao", "dikhaiye", "batao", "wala", "wali",
    "mein", "me", "ka", "ki", "ke", "ek", "bhaiya", "na", "aur", "haan", "baat",
    "uh", "hmm", "has", "be", "from", "by", "brand", "only", "more", "than", "rupees", "rs",
    "inr", "bucks", "approx", "around", "about", "as", "badhiya", "sa",
    "bhai", "yaar", "dost", "kripya", "dekho", "wale", "achha", "sahi", "latest",
    "thoda", "sasta", "mehenga", "waala", "but", "lekin", "no", "not", "except",
    "excluding", "without", "neither", "nor", "other", "anything",
}

PRICE_PREPOSITIONS: Set[str] = {
    "under", "below", "less", "within", "above", "over", "around",
    "approx", "upto", "between", "max", "min", "budget", "price",
    "andar", "kam", "se", "tak", "rupees", "rs", "inr", "bucks", "than",
    "more", "greater", "least", "starting", "starts", "start", "plus",
    "onwards", "upar", "zyada", "jyada", "adhik", "minimum", "maximum", "at",
    "exceeding", "lower", "range",
}

CATEGORY_STEMS: Set[str] = {
    "shoe", "shoes", "sneaker", "sneakers", "sandal", "sandals", "slides",
    "shirt", "shirts", "tshirt", "tshirts", "tee", "tees", "t", "top",
    "jacket", "jackets", "coat", "hoodie", "hoodies", "sweatshirt",
    "dress", "dresses", "kurta", "kurtas", "kurti", "pant", "pants",
    "jeans", "jean", "denims", "lower", "lowers", "trousers",
    "wallet", "wallets", "watch", "watches", "headphone", "headphones",
    "cap", "caps", "hat", "hats", "bag", "bags", "backpack", "backpacks",
}

STYLE_OR_MATERIAL_MODIFIERS: Set[str] = {
    "denim", "leather", "linen", "cotton", "silk", "fleece", "corduroy",
    "canvas", "suede", "satin", "bomber", "puffer", "quilted", "chikankari",
    "bifold", "trifold", "oversized", "printed", "graphic", "pocket",
    "analog", "digital", "wireless", "gaming", "classic", "court",
    "platform", "tapered", "cuffed", "lightweight", "training", "slide",
    "flip", "cushion", "draped", "halterneck", "midi", "mandarin",
    "poplin", "oxford", "baseball", "trucker", "velvet", "wool", "woolen",
    "nylon", "polyester", "mesh", "windbreaker",
}

FILLER_WORDS: Set[str] = {
    "men", "mens", "men's", "women", "womens", "women's",
    "boy", "boys", "girl", "girls", "size", "uk", "color", "colour",
    "pair", "piece", "item", "quality", "product", "type", "good", "nice",
}

# Common non-category descriptors/adjectives that must never fuzzy-match a category or brand
NO_FUZZY_WORDS: Set[str] = (
    STOPWORDS
    | PRICE_PREPOSITIONS
    | STYLE_OR_MATERIAL_MODIFIERS
    | FILLER_WORDS
    | CORRECTION_SIGNALS
    | NEGATION_WORDS
    | set(SINGLE_WORD_CATEGORIES.keys())
    | COLOURS
    | set(COLOUR_MAP.keys())
    | set(ENGLISH_NUMBERS.keys())
    | set(HINDI_NUMBERS.keys())
    | set(SIZE_WORDS.keys())
    | {
        "short", "shorts", "sleeve", "sleeves", "collar", "neck", "v-neck",
        "slim", "regular", "relaxed", "loose", "tight", "heavy", "light",
        "soft", "matte", "glossy", "shiny", "floral", "striped", "checked",
        "solid", "plain", "casual", "formal", "winter", "summer", "spring",
        "athletic", "sport", "sporty", "vintage", "retro", "modern", "urban",
        "street", "outdoor", "indoor", "daily", "everyday", "work", "office",
        "party", "prom", "wedding", "festive", "ethnic", "western", "unisex",
        "youth", "kids", "children", "rated", "rating", "reviews", "review",
        "stock", "budget", "price", "brand", "colour", "color", "style",
        "comfortable", "breathable", "waterproof", "durable", "portable",
        "foldable", "rechargeable", "minimalist", "classy", "trendy",
    }
)

TOP_NON_CATEGORY_PREV: Set[str] = {"low", "high", "laptop", "tank"}
TOP_NON_CATEGORY_NEXT: Set[str] = {
    "rated", "selling", "seller", "pick", "picks", "quality", "brand",
    "brands", "choice", "tier", "notch", "performer", "most", "review", "reviews",
}

YEAR_CONTEXT_PREV: Set[str] = {"latest", "new", "collection", "season", "model", "edition", "year"}
YEAR_CONTEXT_NEXT: Set[str] = {"model", "edition", "collection", "version", "series", "release"}

_RANGE_DASH_RE = re.compile(
    r"^(₹?\d+(?:,\d+)*(?:\.\d+)?k?)[-–](₹?\d+(?:,\d+)*(?:\.\d+)?k?)$",
    re.IGNORECASE,
)


def _strip_punct(tok: str) -> str:
    return re.sub(r"^[^\w₹'%]+|[^\w'%]+$", "", tok.lower())


def tokenize_raw_word(raw_word: str) -> List[Tuple[str, bool, bool]]:
    """Expand a single raw incoming word into normalized (token, had_currency, clause_break) tuples.

    Handles em-dashes ('black—actually'), currency suffixes ('₹1,500/-', 'Rs.1500/-', '1500-rupees'),
    and compact price ranges ('1000-2000', '1k-2k').
    """
    lowered = raw_word.strip().lower()
    if not lowered:
        return []

    has_clause_break = bool(re.search(r"[,;—–]$", lowered) or "—" in lowered)
    # Split on em-dash cleanly so 'red—actually' preserves both tokens
    segments = [seg for seg in re.split(r"[—]+", lowered) if seg]
    out: List[Tuple[str, bool, bool]] = []

    for seg in segments:
        seg = re.sub(r"/-$", "", seg)
        seg = re.sub(r"[,;.!?]+$", "", seg)
        seg = re.sub(r"^[,;.!?]+", "", seg)
        if not seg:
            continue

        # Normalize attached currency prefixes like 'rs.1500', 'rs1500', 'inr1500'
        m_cur = re.match(r"^(rs\.?|inr)\s*(.+)$", seg)
        if m_cur and re.search(r"\d", m_cur.group(2)):
            cur_word = "rs" if m_cur.group(1).startswith("rs") else "inr"
            rest = _strip_punct(re.sub(r"/-$", "", m_cur.group(2)))
            out.append((cur_word, True, has_clause_break))
            if rest:
                out.append((rest, True, has_clause_break))
            continue

        # Compact numeric price range: '1000-2000' or '1k-2k' -> ['from', '1000', 'to', '2000']
        m_rng = _RANGE_DASH_RE.match(seg)
        if m_rng:
            lo_raw = _strip_punct(m_rng.group(1))
            hi_raw = _strip_punct(m_rng.group(2))
            out.append(("from", False, has_clause_break))
            out.append((lo_raw, "₹" in lo_raw, has_clause_break))
            out.append(("to", False, has_clause_break))
            out.append((hi_raw, "₹" in hi_raw, has_clause_break))
            continue

        # Attached rupee suffix: '1500-rupees' / '1500-rs'
        m_suf = re.match(r"^([^-\s]+)-(rupees|rs|inr)$", seg)
        if m_suf:
            amt = _strip_punct(m_suf.group(1))
            if amt:
                out.append((amt, True, has_clause_break))
            out.append((m_suf.group(2), True, has_clause_break))
            continue

        # Preserve en-dash split unless known hyphenated word
        clean = _strip_punct(seg)
        if clean:
            out.append((clean, clean.startswith("₹"), has_clause_break))

    return out


def clean_token(t: str) -> str:
    """Backward-compatible helper normalizing a single token."""
    toks = tokenize_raw_word(t)
    return toks[0][0] if toks else ""


def _parse_small_number(tok: str) -> Optional[float]:
    """Parse word or small numeric value (1..99, including floats like '2.5')."""
    if tok in ENGLISH_NUMBERS:
        return float(ENGLISH_NUMBERS[tok])
    if tok in HINDI_NUMBERS and HINDI_NUMBERS[tok] < 100:
        return float(HINDI_NUMBERS[tok])
    if re.fullmatch(r"\d{1,2}(?:\.\d+)?", tok):
        val = float(tok)
        if 0.0 < val <= 99.0:
            return val
    return None


def parse_price_phrase(
    tokens: List[str], i: int, currency_flags: Optional[List[bool]] = None
) -> Optional[Tuple[int, int]]:
    """Try to parse a price starting at index i. Returns (price_value, end_index) or None."""
    n = len(tokens)
    if i >= n:
        return None

    # 1. Hindi fractions: "saadhe teen hazaar", "saadhe paanch sau", "dhai hazaar", "dedh hazaar"
    if tokens[i] in ("saadhe", "saade") and i + 2 < n:
        digit = _parse_small_number(tokens[i + 1])
        if digit is not None and tokens[i + 2] in ("hazaar", "hazar", "thousand"):
            return (int((digit + 0.5) * 1000), i + 3)
        if digit is not None and tokens[i + 2] in ("sau", "so", "hundred"):
            return (int((digit + 0.5) * 100), i + 3)

    if tokens[i] in ("dhai", "dhaiya") and i + 1 < n and tokens[i + 1] in ("hazaar", "hazar", "thousand"):
        return (2500, i + 2)

    if tokens[i] == "dedh" and i + 1 < n and tokens[i + 1] in ("hazaar", "hazar", "thousand"):
        return (1500, i + 2)

    # 2. Compound half pattern: "two and a half thousand" / "three and a half hundred"
    if (
        i + 4 < n
        and tokens[i + 1 : i + 4] == ["and", "a", "half"]
        and tokens[i + 4] in ("thousand", "hazaar", "hazar", "hundred", "sau", "so")
    ):
        base = _parse_small_number(tokens[i])
        if base is not None:
            mult = 1000 if tokens[i + 4] in ("thousand", "hazaar", "hazar") else 100
            return (int((base + 0.5) * mult), i + 5)

    # 3. Tens + Ones hundred: "forty five hundred", "thirty hundred"
    if tokens[i] in ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"):
        tens = ENGLISH_NUMBERS[tokens[i]]
        if i + 2 < n and tokens[i + 1] in ENGLISH_NUMBERS and ENGLISH_NUMBERS[tokens[i + 1]] < 10 and tokens[i + 2] in ("hundred", "sau", "so"):
            ones = ENGLISH_NUMBERS[tokens[i + 1]]
            return ((tens + ones) * 100, i + 3)
        if i + 1 < n and tokens[i + 1] in ("hundred", "sau", "so"):
            return (tens * 100, i + 2)

    # 4. Small numbers (English, Hindi incl. teens, or digits/floats) + scale word
    num1 = _parse_small_number(tokens[i])
    if num1 is not None and i + 1 < n:
        scale1 = tokens[i + 1]
        if scale1 in ("thousand", "hazaar", "hazar"):
            val = int(round(num1 * 1000))
            # Support optional "and": "two thousand and five hundred" / "two thousand five hundred"
            idx_after_scale = i + 2
            if idx_after_scale < n and tokens[idx_after_scale] == "and":
                idx_after_scale += 1
            if idx_after_scale + 1 < n and tokens[idx_after_scale + 1] in ("hundred", "sau", "so"):
                num2 = _parse_small_number(tokens[idx_after_scale])
                if num2 is not None and num2 < 10:
                    return (val + int(round(num2 * 100)), idx_after_scale + 2)
            return (val, i + 2)

        if scale1 in ("hundred", "sau", "so"):
            return (int(round(num1 * 100)), i + 2)

    # 5. Suffix / currency / integer price tokens: "4k", "0.8k", "₹1500", "1,500", "150"
    tok = tokens[i].replace(",", "")
    has_currency = bool(currency_flags[i]) if currency_flags and i < len(currency_flags) else tok.startswith("₹")
    if tok.startswith("₹"):
        tok = tok[1:]
        has_currency = True

    if tok.endswith("k") and len(tok) > 1:
        try:
            val = float(tok[:-1]) * 1000
            if val > 0:
                return (int(round(val)), i + 1)
        except ValueError:
            pass

    if tok.isdigit():
        val = int(tok)
        prev1 = tokens[i - 1] if i >= 1 else ""
        prev2 = tokens[i - 2] if i >= 2 else ""
        next1 = tokens[i + 1] if i + 1 < n else ""
        has_cur_context = has_currency or prev1 in ("rs", "inr") or next1 in ("rupees", "rs", "inr", "bucks")
        has_price_cue = (
            prev1 in PRICE_PREPOSITIONS
            or prev2 in PRICE_PREPOSITIONS
            or next1 in ("tak", "se", "plus", "onwards", "upar", "zyada", "jyada", "adhik", "budget")
        )

        # Context-gate modern calendar years unless explicit currency/price cue surrounds them
        if 1990 <= val <= 2030 and not has_cur_context and not has_price_cue:
            if prev1 in YEAR_CONTEXT_PREV or next1 in YEAR_CONTEXT_NEXT:
                return None

        if val >= 200 or (val >= 50 and has_cur_context):
            return (val, i + 1)

    return None


def detect_price_direction(tokens: List[str], start_idx: int, end_idx: int) -> str:
    """Determine whether tokens[start_idx:end_idx] represents 'min_price' or 'max_price'."""
    n = len(tokens)

    # Check if an explicit trailing bound belongs to this local clause ("3500 se upar", "2000 se kam")
    if start_idx >= 3:
        prev3 = tokens[start_idx - 3 : start_idx]
        if prev3 in (["not", "less", "than"], ["no", "less", "than"], ["not", "lower", "than"], ["not", "below", "than"]):
            return "min_price"
        if prev3 in (["not", "more", "than"], ["not", "greater", "than"], ["no", "more", "than"]):
            return "max_price"

    if start_idx >= 2:
        prev2 = tokens[start_idx - 2 : start_idx]
        if prev2 in (["not", "over"], ["not", "above"], ["no", "more"], ["less", "than"], ["not", "exceeding"], ["up", "to"]):
            return "max_price"
        if prev2 in (
            ["more", "than"], ["greater", "than"], ["at", "least"],
            ["starting", "from"], ["starting", "at"], ["starts", "at"],
            ["starts", "from"], ["minimum", "of"], ["min", "of"],
            ["no", "less"], ["not", "below"], ["not", "under"],
        ):
            return "min_price"

    # Explicit immediate range cue
    if start_idx >= 1 and tokens[start_idx - 1] == "between":
        return "min_price"

    if start_idx >= 1 and tokens[start_idx - 1] in ("and", "to", "se"):
        local_window = tokens[max(0, start_idx - 5) : start_idx]
        if any(tok in ("between", "range", "from") for tok in local_window):
            # Avoid reading "from BrandName" as a price range
            if tokens[start_idx - 1] == "to" or "between" in local_window or "range" in local_window:
                return "max_price"
            if tokens[start_idx - 1] == "se" and "from" in local_window:
                return "max_price"

    if start_idx >= 1:
        prev1 = tokens[start_idx - 1]
        if prev1 in ("above", "over", "min", "minimum", "exceeding"):
            return "min_price"
        if prev1 in ("from", "starts", "starting"):
            # "from 1000" -> min_price; ensure not preceded by "under"/"below"
            if start_idx < 2 or tokens[start_idx - 2] not in ("under", "below"):
                return "min_price"
        if prev1 in ("under", "below", "max", "within", "upto", "budget"):
            return "max_price"

    # Lookahead cues
    if end_idx < n:
        if end_idx + 2 <= n:
            next2 = tokens[end_idx : end_idx + 2]
            if next2 in (
                ["se", "zyada"], ["se", "jyada"], ["se", "upar"], ["se", "adhik"],
                ["and", "above"], ["or", "above"], ["and", "more"], ["or", "more"],
                ["and", "over"], ["or", "over"],
            ):
                return "min_price"
            if next2 in (["se", "kam"], ["ke", "andar"], ["ke", "neeche"]):
                return "max_price"
        if end_idx + 3 <= n and tokens[end_idx : end_idx + 3] in (["se", "bhi", "zyada"], ["se", "bhi", "upar"]):
            return "min_price"
        next1 = tokens[end_idx]
        if next1 in ("plus", "onwards", "upar", "zyada", "jyada", "adhik"):
            return "min_price"
        if next1 in ("to",) and end_idx + 1 < n and parse_price_phrase(tokens, end_idx + 1) is not None:
            return "min_price"

    return "max_price"


class IncrementalExtractor:
    """Pure-prefix incremental extractor over streaming word inputs."""

    def __init__(self, catalogue_index=None):
        self.cat_idx = catalogue_index
        self.raw_words: List[str] = []
        self.tokens: List[str] = []
        self.token_word_indices: List[int] = []
        self.token_currency: List[bool] = []
        self.token_clause_break: List[bool] = []
        self.token_raw_upper: List[str] = []
        self.state = FilterState()
        self.last_correction_word: Optional[int] = None
        self.words_since_last_slot_change = 0
        self.boundary_cue_seen = False
        self.is_code_mixed = False
        self.correction_seen = False

    def process_word(self, raw_word: str, word_index: int) -> FilterState:
        """Append one word, normalize into token(s), and re-extract prefix state."""
        self.raw_words.append(raw_word)
        raw_stripped = re.sub(r"[,;.!?]+$", "", raw_word.strip())
        expanded = tokenize_raw_word(raw_word)

        for tok, had_cur, has_brk in expanded:
            self.tokens.append(tok)
            self.token_word_indices.append(word_index)
            self.token_currency.append(had_cur)
            self.token_clause_break.append(has_brk)
            self.token_raw_upper.append(raw_stripped if len(expanded) == 1 else tok)

            if tok in HINDI_COLOURS or tok in HINDI_FUNCTION_WORDS or (tok in HINDI_NUMBERS and tok != "do"):
                self.is_code_mixed = True
            elif len(self.tokens) >= 2 and self.tokens[-2] == "do" and tok in ("hazaar", "hazar", "sau", "so"):
                self.is_code_mixed = True

            if tok in CORRECTION_SIGNALS:
                self.correction_seen = True
                self.last_correction_word = word_index

        self._extract_all_slots(word_index)
        return self.state

    def _fuzzy_allowed(self, tok: str) -> bool:
        return len(tok) >= FUZZY_MIN_LEN and tok not in NO_FUZZY_WORDS

    def _extract_all_slots(self, current_word_index: int) -> None:
        """Pure-prefix extraction with coordinated negation, safe 'no' routing, and validation."""
        tokens = self.tokens
        w_indices = self.token_word_indices
        cur_flags = self.token_currency
        brk_flags = self.token_clause_break
        raw_uppers = self.token_raw_upper
        n = len(tokens)

        self.state.clear_exclusions()
        slots_found: Dict[str, Tuple[Any, int, str]] = {}
        slots_end_idx: Dict[str, int] = {}
        price_token_positions: Dict[str, int] = {}
        negated_ends: Dict[int, str] = {}

        # Precompute token positions of explicit correction cues for bounded price-bound invalidation
        correction_tok_indices = [idx for idx, t in enumerate(tokens) if t in CORRECTION_SIGNALS]

        def is_safe_no_correction(no_idx: int, slot_hint: Optional[str]) -> bool:
            """Return True only when 'no' is a price range marker, next to an explicit correction verb,
            or immediately overwrites a same-slot value within <= 2 tokens with no intervening other slots.
            """
            if no_idx + 1 < n and tokens[no_idx + 1] in ("more", "less"):
                return True
            if no_idx > 0 and tokens[no_idx - 1] in CORRECTION_SIGNALS:
                return True
            for k in range(no_idx + 1, min(n, no_idx + 3)):
                if tokens[k] in CORRECTION_SIGNALS:
                    return True
            if slot_hint is not None and slot_hint in slots_end_idx:
                prev_end = slots_end_idx[slot_hint]
                if (no_idx - prev_end) <= 2 and all(
                    other_idx < prev_end for k, other_idx in slots_end_idx.items() if k != slot_hint
                ):
                    return True
            return False

        def is_negated(start_i: int, slot_hint: Optional[str] = None) -> bool:
            # 1. Explicit preceding negation cue
            if start_i > 0 and tokens[start_i - 1] in NEGATION_WORDS:
                return True
            if start_i > 0 and tokens[start_i - 1] == "no":
                if not is_safe_no_correction(start_i - 1, slot_hint):
                    return True
            if start_i > 1 and tokens[start_i - 2 : start_i] in (["other", "than"], ["instead", "of"]):
                return True
            # 2. Coordinated negation ("except black or red", "not cotton or linen")
            if start_i >= 2 and tokens[start_i - 1] in ("or", "and", "nor"):
                prev_end = start_i - 1
                if prev_end in negated_ends:
                    return True
            return False

        def register_slot(slot_name: str, val: Any, start_i: int, end_i: int, prov: str) -> None:
            w_idx = w_indices[start_i]
            if is_negated(start_i, slot_hint=slot_name):
                self.state.exclude_filter(slot_name, str(val))
                negated_ends[end_i] = slot_name
                if slot_name in slots_found:
                    existing_val = slots_found[slot_name][0]
                    if str(existing_val).lower() == str(val).lower():
                        del slots_found[slot_name]
                        slots_end_idx.pop(slot_name, None)
            else:
                slots_found[slot_name] = (val, w_idx, prov)
                slots_end_idx[slot_name] = end_i - 1

        i = 0
        while i < n:
            tok = tokens[i]

            # Track safe 'no' acting as correction signal (triggers cooldown)
            if tok == "no":
                if i + 1 < n and tokens[i + 1] in CORRECTION_SIGNALS:
                    self.correction_seen = True
                    self.last_correction_word = w_indices[i]

            # 1. Multi-word brand
            matched_brand = False
            for phrase, brand_name in MULTI_WORD_BRANDS:
                plen = len(phrase)
                if tokens[i : i + plen] == phrase:
                    register_slot("brand", brand_name, i, i + plen, " ".join(phrase))
                    i += plen
                    matched_brand = True
                    break
            if matched_brand:
                continue

            # 2. Single-word brand (exact)
            if tok in BRANDS_LOWER:
                register_slot("brand", BRANDS_LOWER[tok], i, i + 1, tok)
                i += 1
                continue

            # 3. Safe fuzzy brand
            if self._fuzzy_allowed(tok):
                matched_fuzzy_brand = None
                for b_low, b_orig in BRANDS_LOWER.items():
                    if len(b_low) >= FUZZY_MIN_LEN and levenshtein_1(tok, b_low):
                        matched_fuzzy_brand = b_orig
                        break
                if matched_fuzzy_brand:
                    register_slot("brand", matched_fuzzy_brand, i, i + 1, tok)
                    i += 1
                    continue

            # 4. Multi-word categories (skip negated material + category like "not leather jacket"? No: only fuzzy guarded)
            matched_cat = False
            for phrase, cat_name in MULTI_WORD_CATEGORIES:
                plen = len(phrase)
                if i + plen <= n:
                    window = tokens[i : i + plen]
                    match = True
                    for p_word, w_word in zip(phrase, window):
                        if p_word != w_word:
                            if self._fuzzy_allowed(w_word) and len(p_word) >= FUZZY_MIN_LEN and levenshtein_1(p_word, w_word):
                                continue
                            match = False
                            break
                    if match:
                        # Avoid swallowing negated standalone material ("not leather jacket" -> treat jacket positive if needed)
                        register_slot("category", cat_name, i, i + plen, " ".join(window))
                        i += plen
                        matched_cat = True
                        break
            if matched_cat:
                continue

            # 5. Single-word category (exact + synonyms, with "top rated"/"low top" guard)
            if tok in SINGLE_WORD_CATEGORIES:
                if tok == "top":
                    prev_t = tokens[i - 1] if i > 0 else ""
                    next_t = tokens[i + 1] if i + 1 < n else ""
                    if prev_t in TOP_NON_CATEGORY_PREV or next_t in TOP_NON_CATEGORY_NEXT or next_t.isdigit():
                        i += 1
                        continue
                register_slot("category", SINGLE_WORD_CATEGORIES[tok], i, i + 1, tok)
                i += 1
                continue

            # 6. Safe fuzzy category
            if self._fuzzy_allowed(tok):
                matched_fuzzy_cat = None
                for c_syn, c_canon in SINGLE_WORD_CATEGORIES.items():
                    if len(c_syn) >= FUZZY_MIN_LEN and levenshtein_1(tok, c_syn):
                        matched_fuzzy_cat = c_canon
                        break
                if matched_fuzzy_cat:
                    register_slot("category", matched_fuzzy_cat, i, i + 1, tok)
                    i += 1
                    continue

            # 7. Compound colours
            matched_col = False
            for phrase, col_name in COMPOUND_COLOURS:
                plen = len(phrase)
                if tokens[i : i + plen] == phrase:
                    register_slot("colour", col_name, i, i + plen, " ".join(phrase))
                    i += plen
                    matched_col = True
                    break
            if matched_col:
                continue

            # 8. Single-word colours
            if tok in COLOURS:
                register_slot("colour", tok, i, i + 1, tok)
                i += 1
                continue
            if tok in COLOUR_MAP:
                register_slot("colour", COLOUR_MAP[tok], i, i + 1, tok)
                i += 1
                continue

            # 8b. Negated material/style modifiers ("not suede", "no synthetic", "without cotton or linen")
            if tok in STYLE_OR_MATERIAL_MODIFIERS or (
                is_negated(i, slot_hint="token") and tok not in STOPWORDS and tok not in PRICE_PREPOSITIONS
            ):
                if tok in STYLE_OR_MATERIAL_MODIFIERS and is_negated(i, slot_hint="token"):
                    self.state.exclude_token(tok)
                    negated_ends[i + 1] = "token"
                    i += 1
                    continue

            # 9. Price phrases
            p_res = parse_price_phrase(tokens, i, cur_flags)
            if p_res:
                val, end_idx = p_res
                slot_key = detect_price_direction(tokens, i, end_idx)
                opp = "max_price" if slot_key == "min_price" else "min_price"
                # Clear opposite price bound if a correction occurred between them
                if opp in slots_found and opp in price_token_positions:
                    opp_pos = price_token_positions[opp]
                    if any(opp_pos < cpos < i for cpos in correction_tok_indices):
                        slots_found.pop(opp, None)
                price_token_positions[slot_key] = i
                register_slot(slot_key, val, i, end_idx, " ".join(tokens[i:end_idx]))
                i = end_idx
                continue

            # 10. Size phrases
            if tokens[i : i + 2] == ["extra", "large"]:
                register_slot("size", "XL", i, i + 2, "extra large")
                i += 2
                continue
            if tokens[i : i + 2] == ["extra", "small"]:
                register_slot("size", "XS", i, i + 2, "extra small")
                i += 2
                continue
            if tokens[i : i + 3] == ["double", "extra", "large"]:
                register_slot("size", "XXL", i, i + 3, "double extra large")
                i += 3
                continue
            if tokens[i : i + 2] == ["double", "xl"]:
                register_slot("size", "XXL", i, i + 2, "double xl")
                i += 2
                continue
            if tok in ("small", "medium", "large", "xs", "xl", "xxl", "2xl", "xxs"):
                register_slot("size", SIZE_WORDS.get(tok, tok.upper()), i, i + 1, tok)
                i += 1
                continue
            # Single-letter S/M/L only when literally uppercase in raw input (never "i m" or "it s")
            if tok in ("s", "m", "l") and raw_uppers[i] in ("S", "M", "L"):
                register_slot("size", tok.upper(), i, i + 1, tok)
                i += 1
                continue

            if tok in ("size", "uk", "waist", "number") and i + 1 < n:
                next_t = tokens[i + 1]
                num = ENGLISH_NUMBERS.get(next_t) or HINDI_NUMBERS.get(next_t) or SIZE_HOMOPHONES.get(next_t)
                if num is not None and str(num) in ALL_SIZES:
                    register_slot("size", str(num), i, i + 2, f"{tok} {next_t}")
                    i += 2
                    continue
                if next_t in ALL_SIZES or next_t.upper() in ALL_SIZES:
                    sz_norm = next_t.upper() if next_t.isalpha() else next_t
                    register_slot("size", sz_norm, i, i + 2, f"{tok} {next_t}")
                    i += 2
                    continue

            if i + 1 < n and tokens[i + 1] in ("uk", "waist", "size", "number"):
                num = ENGLISH_NUMBERS.get(tok) or HINDI_NUMBERS.get(tok) or SIZE_HOMOPHONES.get(tok)
                if num is not None and str(num) in ALL_SIZES:
                    register_slot("size", str(num), i, i + 2, f"{tok} {tokens[i + 1]}")
                    i += 2
                    continue
                if tok in ALL_SIZES or tok.upper() in ALL_SIZES:
                    sz_norm = tok.upper() if tok.isalpha() else tok
                    register_slot("size", sz_norm, i, i + 2, f"{tok} {tokens[i + 1]}")
                    i += 2
                    continue

            # Explicit correction cues preceding bare size token (guard against "sorry for", "actually to")
            corr_prev = (
                tok in ("actually", "sorry", "oops", "wait")
                or (i > 0 and tokens[i - 1 : i + 1] in (["make", "it"], ["make", "that"], ["change", "to"]))
            )
            if corr_prev and i + 1 < n:
                next_t = tokens[i + 1]
                if next_t not in ("for", "to", "too", "won"):
                    num = ENGLISH_NUMBERS.get(next_t) or HINDI_NUMBERS.get(next_t)
                    if num is None and "size" in slots_found and next_t == "ate":
                        num = SIZE_HOMOPHONES.get(next_t)
                    if num is not None and str(num) in ALL_SIZES:
                        register_slot("size", str(num), i + 1, i + 2, next_t)
                        i += 2
                        continue
                    if next_t in ALL_SIZES or next_t.upper() in ALL_SIZES:
                        sz_norm = next_t.upper() if next_t.isalpha() else next_t
                        register_slot("size", sz_norm, i + 1, i + 2, next_t)
                        i += 2
                        continue

            # Bare numeric footwear sizes (6-11) when active category is footwear and context is non-hazard
            if (
                tok in ("6", "7", "8", "9", "10", "11")
                and "category" in slots_found
                and str(slots_found["category"][0]) in ("running shoes", "sandals", "sneakers")
            ):
                prev_t = tokens[i - 1] if i > 0 else ""
                prev2_t = tokens[i - 2] if i > 1 else ""
                next_t = tokens[i + 1] if i + 1 < n else ""
                hazard_tokens = (
                    PRICE_PREPOSITIONS
                    | {
                        "%", "percent", "off", "star", "stars", "rating", "rated",
                        "review", "reviews", "day", "days", "hour", "hours", "hr", "hrs",
                        "week", "weeks", "month", "months", "year", "years", "pack",
                        "packs", "pair", "pairs", "piece", "pieces", "pcs", "top",
                        "bottom", "no", "limit", "drop", "mm", "cm", "inch", "inches",
                        "gb", "kg", "g", "mah", "rs", "inr", "₹", "rupees", "bucks", "of",
                    }
                )
                if prev_t not in hazard_tokens and prev2_t not in ("top", "pack", "packs") and next_t not in hazard_tokens:
                    register_slot("size", tok, i, i + 1, tok)
                    i += 1
                    continue

            i += 1

        # Resolve mutually inconsistent price bounds (min_price > max_price -> latest bound wins)
        if "min_price" in slots_found and "max_price" in slots_found:
            if int(slots_found["min_price"][0]) > int(slots_found["max_price"][0]):
                min_pos = price_token_positions.get("min_price", -1)
                max_pos = price_token_positions.get("max_price", -1)
                if min_pos > max_pos:
                    slots_found.pop("max_price", None)
                else:
                    slots_found.pop("min_price", None)

        # 11. Catalogue Grounding (Mutual Inference)
        if "size" in slots_found and "category" not in slots_found:
            s_val = str(slots_found["size"][0]).lower()
            if s_val in SIZE_EXCLUSIVE_CATEGORY:
                slots_found["category"] = (SIZE_EXCLUSIVE_CATEGORY[s_val], slots_found["size"][1], "inferred_from_size")

        if "brand" in slots_found and "category" not in slots_found:
            b_low = str(slots_found["brand"][0]).lower()
            if b_low in BRAND_EXCLUSIVE_CATEGORY:
                slots_found["category"] = (BRAND_EXCLUSIVE_CATEGORY[b_low], slots_found["brand"][1], "inferred_from_brand")

        # Post-scan category-consistent size validation (drops stale sizes after category switch or on sizeless items)
        if "category" in slots_found and "size" in slots_found:
            cat_val = str(slots_found["category"][0]).lower()
            sz_val = str(slots_found["size"][0]).lower()
            if cat_val in CATEGORIES and sz_val not in CATEGORY_SIZES.get(cat_val, set()):
                slots_found.pop("size", None)

        # Sync FilterState and reset stability counter whenever any slot is added, updated, or cleared
        slot_changed = False
        for slot in ("category", "colour", "brand", "size", "max_price", "min_price"):
            if slot in slots_found:
                val, w_idx, prov = slots_found[slot]
                current_fv = getattr(self.state, slot)
                if current_fv is None or current_fv.value != val:
                    self.state.set_filter(
                        slot=slot,
                        value=val,
                        confidence=0.98,
                        word_index=w_idx,
                        provenance=[prov],
                        source_lang="hi" if self.is_code_mixed else "en",
                    )
                    slot_changed = True
            else:
                if self.state.clear_filter(slot, word_index=current_word_index):
                    slot_changed = True

        self.get_residual_query()
        if slot_changed:
            self.words_since_last_slot_change = 0
        else:
            self.words_since_last_slot_change += 1

    def has_closure_cue(self) -> bool:
        """Check if recent tokens indicate query completion without treating '.' or '?' as commit cues."""
        tokens = self.tokens
        if not tokens:
            return False

        if tokens[-1] in UNIVERSAL_CLOSURE_WORDS:
            return True
        if (
            len(tokens) >= 2
            and tokens[-2] in UNIVERSAL_CLOSURE_WORDS
            and self.words_since_last_slot_change >= 1
        ):
            return True

        for cp in CLOSURE_PHRASES:
            cplen = len(cp)
            if len(tokens) >= cplen and tokens[-cplen:] == cp:
                return True

        if len(tokens) >= 2:
            prep_idx = None
            if tokens[-2] in ("for", "as"):
                prep_idx = -2
            elif len(tokens) >= 3 and tokens[-3] in ("for", "as") and tokens[-2] in ("a", "an", "the", "my"):
                prep_idx = -3

            if prep_idx is not None:
                last_tok = tokens[-1]
                if last_tok not in ("under", "below", "less", "max", "budget", "above", "over", "within", "upto", "starting"):
                    if last_tok not in SINGLE_WORD_CATEGORIES and last_tok not in COLOURS and last_tok not in ALL_SIZES:
                        return True

        return False

    def is_in_cooldown(self, current_word_index: int) -> bool:
        """Return True if agent is within CORRECTION_COOLDOWN words of last correction."""
        if self.last_correction_word is None:
            return False
        return (current_word_index - self.last_correction_word) < CORRECTION_COOLDOWN

    def get_residual_query(self) -> str:
        """Compute non-filter descriptive tokens while excluding negated terms and updating state modifiers."""
        tokens = self.tokens
        consumed_tokens: Set[str] = set()
        for s in ("category", "colour", "brand", "size", "max_price", "min_price"):
            fv = getattr(self.state, s)
            if fv is not None:
                for p in fv.provenance:
                    for word in p.lower().split():
                        consumed_tokens.add(word)
                for word in str(fv.value).lower().split():
                    consumed_tokens.add(word)

        for exc_vals in self.state.excluded.values():
            for ev in exc_vals:
                consumed_tokens.update(str(ev).lower().split())
        consumed_tokens.update(self.state.excluded_tokens)

        if self.state.size is not None:
            consumed_tokens.update({
                "extra", "small", "medium", "large", "xs", "xl", "xxl", "2xl", "xxs",
                "size", "uk", "waist", "number", "double",
            })

        res_tokens: List[str] = []
        informative_mods: Set[str] = set()
        for t in tokens:
            t_clean = t.lower()
            if t_clean in self.state.excluded_tokens:
                continue

            if t_clean in STYLE_OR_MATERIAL_MODIFIERS:
                informative_mods.add(t_clean)
                if t_clean not in res_tokens:
                    res_tokens.append(t_clean)
                continue

            if t_clean in consumed_tokens:
                continue

            if (
                t_clean not in STOPWORDS
                and t_clean not in UNIVERSAL_CLOSURE_WORDS
                and t_clean not in PRICE_PREPOSITIONS
                and t_clean not in CATEGORY_STEMS
                and t_clean not in FILLER_WORDS
                and t_clean not in NEGATION_WORDS
            ):
                if t_clean not in res_tokens:
                    res_tokens.append(t_clean)

        self.state.residual_tokens = res_tokens
        self.state.informative_modifiers = informative_mods
        return " ".join(res_tokens)

    def flush(self) -> FilterState:
        """Flush final tokens and update residual query."""
        self._extract_all_slots(len(self.raw_words))
        self.get_residual_query()
        return self.state
