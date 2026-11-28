"""Build external real-world evaluation datasets grounded in catalogue.csv.

Downloads and adapts:
1. Ionio-ai/ecommerce-search-extraction -> data/external_ionio.jsonl (~180 rows)
2. tasksource/esci (us + Exact) -> data/external_esci.jsonl (~100 rows)

Uses ONLY Python standard library + local search.py (never imports agent/).
All emitted rows satisfy evaluate.py JSONL schema, words == text.split(),
int INR prices, unique target grounding len(search("", active_filters)) == 1,
and honest ground-truth phrase-span earliest.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import search  # noqa: E402


IONIO_RAW_URL = (
    "https://huggingface.co/datasets/Ionio-ai/ecommerce-search-extraction"
    "/resolve/main/data/train.jsonl"
)
HF_ROWS_URL = (
    "https://datasets-server.huggingface.co/rows"
    "?dataset=Ionio-ai/ecommerce-search-extraction&config=default&split=train"
)
ESCI_SEARCH_URL = (
    "https://datasets-server.huggingface.co/search"
    "?dataset=tasksource/esci&config=default"
)

ALL_CATEGORIES = [
    "running shoes",
    "sneakers",
    "sandals",
    "t-shirts",
    "shirts",
    "jeans",
    "track pants",
    "hoodies",
    "jackets",
    "dresses",
    "kurtas",
    "backpacks",
    "caps",
    "wallets",
    "watches",
    "headphones",
]

SIZELESS_CATEGORIES = {"backpacks", "caps", "headphones", "wallets", "watches"}
FOOTWEAR_CATEGORIES = {"running shoes", "sandals", "sneakers"}

PT_MAP: dict[str, str] = {
    # running shoes
    "running shoes": "running shoes",
    "running shoe": "running shoes",
    "trail running shoes": "running shoes",
    "road running shoes": "running shoes",
    "marathon running shoes": "running shoes",
    "men's running shoes": "running shoes",
    "women's running shoes": "running shoes",
    "running_shoes": "running shoes",
    "jogging shoes": "running shoes",
    # sneakers
    "sneakers": "sneakers",
    "sneaker": "sneakers",
    "casual shoes": "sneakers",
    "loafers": "sneakers",
    "cross-training shoes": "sneakers",
    "walking shoes": "sneakers",
    "canvas sneakers": "sneakers",
    "leather sneakers": "sneakers",
    # sandals
    "sandals": "sandals",
    "sandal": "sandals",
    "slides": "sandals",
    "flip flops": "sandals",
    "flip-flops": "sandals",
    "slippers": "sandals",
    "sport sandals": "sandals",
    # t-shirts
    "t-shirt": "t-shirts",
    "t-shirts": "t-shirts",
    "tshirt": "t-shirts",
    "tshirts": "t-shirts",
    "tee": "t-shirts",
    "tees": "t-shirts",
    "polo shirt": "t-shirts",
    "polo": "t-shirts",
    "graphic t-shirt": "t-shirts",
    "graphic tee": "t-shirts",
    "men's t-shirt": "t-shirts",
    "women's t-shirt": "t-shirts",
    # shirts
    "shirt": "shirts",
    "shirts": "shirts",
    "dress shirt": "shirts",
    "casual shirt": "shirts",
    "button-down shirt": "shirts",
    "button down shirt": "shirts",
    "linen shirt": "shirts",
    "flannel shirt": "shirts",
    "oxford shirt": "shirts",
    "casual button-down shirt": "shirts",
    "formal shirt": "shirts",
    "men's dress shirt": "shirts",
    "denim shirt": "shirts",
    # jeans
    "jeans": "jeans",
    "denim jeans": "jeans",
    "skinny jeans": "jeans",
    "straight jeans": "jeans",
    "slim jeans": "jeans",
    # track pants
    "track pants": "track pants",
    "track pant": "track pants",
    "joggers": "track pants",
    "sweatpants": "track pants",
    "running pants": "track pants",
    # hoodies
    "hoodie": "hoodies",
    "hoodies": "hoodies",
    "sweatshirt": "hoodies",
    "pullover hoodie": "hoodies",
    "fleece hoodie": "hoodies",
    "zip-up hoodie": "hoodies",
    # jackets
    "jacket": "jackets",
    "jackets": "jackets",
    "denim jacket": "jackets",
    "winter jacket": "jackets",
    "winter coat": "jackets",
    "bomber jacket": "jackets",
    "rain jacket": "jackets",
    "puffer jacket": "jackets",
    "windbreaker": "jackets",
    "hiking jacket": "jackets",
    "down jacket": "jackets",
    "leather jacket": "jackets",
    "casual jacket": "jackets",
    # dresses
    "dress": "dresses",
    "dresses": "dresses",
    "summer dress": "dresses",
    "maxi dress": "dresses",
    "midi dress": "dresses",
    "shirt dress": "dresses",
    "wrap dress": "dresses",
    "cocktail dress": "dresses",
    "sundress": "dresses",
    "formal dress": "dresses",
    # kurtas
    "kurta": "kurtas",
    "kurtas": "kurtas",
    "kurti": "kurtas",
    "kurtis": "kurtas",
    # backpacks
    "backpack": "backpacks",
    "backpacks": "backpacks",
    "hiking backpack": "backpacks",
    "travel backpack": "backpacks",
    "laptop backpack": "backpacks",
    "daypack": "backpacks",
    "school backpack": "backpacks",
    # caps
    "cap": "caps",
    "caps": "caps",
    "baseball cap": "caps",
    "trucker cap": "caps",
    "hat": "caps",
    "beanie": "caps",
    # wallets
    "wallet": "wallets",
    "wallets": "wallets",
    "leather wallet": "wallets",
    "bifold wallet": "wallets",
    "card holder": "wallets",
    "trifold wallet": "wallets",
    "slim wallet": "wallets",
    # watches
    "watch": "watches",
    "watches": "watches",
    "wristwatch": "watches",
    "smartwatch": "watches",
    "analog watch": "watches",
    "chronograph watch": "watches",
    "digital watch": "watches",
    "sports watch": "watches",
    "dress watch": "watches",
    # headphones
    "headphones": "headphones",
    "headphone": "headphones",
    "wireless headphones": "headphones",
    "over-ear headphones": "headphones",
    "over-ear wireless headphones": "headphones",
    "wireless over-ear headphones": "headphones",
    "earbuds": "headphones",
    "wireless earbuds": "headphones",
    "true wireless earbuds": "headphones",
    "wireless_earbuds": "headphones",
    "gaming headset": "headphones",
    "noise cancelling headphones": "headphones",
    "wireless noise-cancelling headphones": "headphones",
    "wireless noise-canceling headphones": "headphones",
    "bluetooth headphones": "headphones",
    "on-ear headphones": "headphones",
    "headset": "headphones",
}

CANON_COLOURS = {
    "beige", "black", "blue", "brown", "gold", "green", "grey", "maroon",
    "navy", "olive", "pink", "red", "silver", "tan", "white", "yellow",
}

COLOUR_SYNONYMS = {
    "gray": "grey",
    "charcoal": "grey",
    "slate": "grey",
    "ash": "grey",
    "dark grey": "grey",
    "dark gray": "grey",
    "light grey": "grey",
    "light gray": "grey",
    "dark blue": "navy",
    "deep blue": "navy",
    "indigo": "navy",
    "navy blue": "navy",
    "sky blue": "blue",
    "light blue": "blue",
    "teal": "blue",
    "cyan": "blue",
    "royal blue": "blue",
    "off-white": "white",
    "off white": "white",
    "ivory": "white",
    "cream": "beige",
    "burgundy": "maroon",
    "wine": "maroon",
    "crimson": "red",
    "khaki": "tan",
    "chocolate": "brown",
    "coffee": "brown",
    "camel": "brown",
    "mustard": "yellow",
    "amber": "yellow",
    "rose": "pink",
    "emerald": "green",
    "forest": "green",
    "forest green": "green",
    "mint": "green",
    "olive green": "olive",
    "golden": "gold",
}

SIZE_ALIASES = {
    "extra small": "XS",
    "extra-small": "XS",
    "xs": "XS",
    "small": "S",
    "s": "S",
    "medium": "M",
    "med": "M",
    "m": "M",
    "large": "L",
    "l": "L",
    "extra large": "XL",
    "extra-large": "XL",
    "xl": "XL",
    "double xl": "XXL",
    "2xl": "XXL",
    "xxl": "XXL",
}

COMMON_FOREIGN_BRANDS = [
    "nike", "adidas", "sony", "bose", "apple", "samsung", "puma", "reebok",
    "under armour", "underarmour", "ralph lauren", "columbia", "levi's", "levis", "levi",
    "new balance", "champion", "timberland", "seiko", "casio", "fossil", "garmin", "jbl",
    "sennheiser", "beats", "anker", "north face", "the north face", "patagonia",
    "calvin klein", "tommy hilfiger", "tommy hilfinger", "hanes", "gildan", "carhartt",
    "vans", "converse", "chuck taylor all star", "chuck taylor", "skechers", "asics",
    "brooks", "hoka", "salomon", "merrell", "fjallraven", "jansport", "oakley",
    "new era", "yeti", "bellroy", "ridge", "coach", "tumi", "samsonite", "ray-ban",
    "ray ban", "gucci", "zara", "uniqlo", "gap", "old navy", "wrangler", "lee",
    "dockers", "anker soundcore", "soundcore", "skullcandy", "audio-technica", "shure",
    "osprey", "jabra", "fruit of the loom", "mizzen and main", "panerai", "tissot",
    "timex", "titan", "fastrack", "rolex", "omega", "citizen", "swatch", "fila",
    "saucony", "mizuno", "birkenstock", "crocs", "lululemon", "gymshark", "arcteryx",
    "arc'teryx", "deuter", "gregory", "kelty", "swissgear", "swiss gear", "herschel",
    "wh-1000xm5", "elite 75t", "venu 2 plus", "airpods", "pegasus", "ultraboost",
]

NOISE_HAZARD_RE = re.compile(
    r"\b("
    r"\d+\+?\s*(star|stars|review|reviews|oz|lbs?|pounds?|hours?|hrs?|days?|weeks?|"
    r"months?|years?|mah|ohm|ohms|mm|cm|inch|inches|gb|tb|ram|watt|watts|fps|4k|"
    r"1080p|pairs?|drop|neck|sleeve|inseam|width|pack|packs|count|pcs|pieces|"
    r"liters?|litres?|ml|mhz|ghz|db)\b"
    r"|\d+[-\s]+(?:liter|liters|litre|litres)\b"
    r"|\bpacks?\s+of\b|\d+\s*x\s*\d+|\d+\.5\b"
    r"|free\s+shipping|prime\s+(?:shipping|eligible)|best\s+match|no\s+brand\s+preference"
    r"|pantone|bluetooth\s*\d|rated\s+\d|rating\s+\d|review\s+\d|top\s+\d+|nephew.*?\d+|he's\s+like\s+\d+"
    r"|days?\s+battery|battery\s+life"
    r"|price\s+\d+\s*[-–]\s*\d+|sort\s+best\s+match"
    r"|cheaper\s+than|similar\s+to|bulk\b"
    r"|iphone|samsung\s+galaxy|pixel\s+\d|macbook|ipad|airpods\s+pro\s+\d"
    r"|case\s+for|watch\s+band|watch\s+strap|watch\s+winder|screen\s+protector"
    r"|wallet\s+case|phone\s+case|replacement\s+earpads|ear\s+pads|charger|cable"
    r")"
    r"|(?:^|\s)-[a-z0-9\-']+\b",
    re.IGNORECASE,
)

NON_ENGLISH_RE = re.compile(
    r"\b(para|con|sin|mujeres|hombres|hombre|mujer|zapatos|camisa|pantalones|"
    r"vestido|reloj|mochila|cartera|gorra|sudadera|chaqueta|overol|negro|azul|rojo)\b",
    re.IGNORECASE,
)

# Material words verifiable against catalogue title+description
KNOWN_MATERIALS = {
    "leather", "suede", "cotton", "polyester", "nylon", "linen", "denim",
    "silk", "wool", "fleece", "canvas", "velvet", "corduroy", "mesh", "satin",
    "quilted", "puffer", "bomber",
}

ESCI_PROBES = [
    ("running shoes", "running shoes"),
    ("sneakers", "sneakers"),
    ("sandals", "sandals"),
    ("flip flops", "sandals"),
    ("t-shirt", "t-shirts"),
    ("dress shirt", "shirts"),
    ("jeans", "jeans"),
    ("track pants", "track pants"),
    ("joggers", "track pants"),
    ("hoodie", "hoodies"),
    ("denim jacket", "jackets"),
    ("dress", "dresses"),
    ("kurta", "kurtas"),
    ("kurti", "kurtas"),
    ("backpack", "backpacks"),
    ("baseball cap", "caps"),
    ("leather wallet", "wallets"),
    ("wristwatch", "watches"),
    ("headphones", "headphones"),
]

# Category word hints to verify ESCI query text really refers to the intended category
ESCI_CAT_CUES: dict[str, tuple[str, ...]] = {
    "running shoes": ("running shoe", "running shoes", "trail shoe", "jogging shoe"),
    "sneakers": ("sneaker", "sneakers", "casual shoe", "loafers", "walking shoe"),
    "sandals": ("sandal", "sandals", "slides", "flip flop", "flip-flop", "slipper"),
    "t-shirts": ("t-shirt", "t-shirts", "tshirt", "tshirts", "tee", "tees", "polo"),
    "shirts": ("shirt", "shirts", "button down", "button-down", "oxford", "flannel"),
    "jeans": ("jeans", "denim jeans"),
    "track pants": ("track pant", "track pants", "jogger", "joggers", "sweatpant", "sweatpants"),
    "hoodies": ("hoodie", "hoodies", "sweatshirt", "sweatshirts"),
    "jackets": ("jacket", "jackets", "windbreaker", "coat", "bomber", "puffer"),
    "dresses": ("dress", "dresses", "sundress", "maxi dress", "midi dress"),
    "kurtas": ("kurta", "kurtas", "kurti", "kurtis"),
    "backpacks": ("backpack", "backpacks", "daypack", "rucksack"),
    "caps": ("cap", "caps", "baseball cap", "trucker cap", "hat", "beanie"),
    "wallets": ("wallet", "wallets", "bifold", "trifold", "card holder"),
    "watches": ("watch", "watches", "wristwatch", "smartwatch", "chronograph"),
    "headphones": ("headphone", "headphones", "earbuds", "earbud", "headset", "earphone"),
}


class RateLimitedFetcher:
    """Polite stdlib HTTP fetcher with spacing + Retry-After exponential backoff."""

    def __init__(self, min_spacing: float = 0.65):
        self.min_spacing = min_spacing
        self._last_hf_api_ts = 0.0

    def _sleep_if_needed(self, url: str) -> None:
        if "datasets-server.huggingface.co" in url:
            elapsed = time.monotonic() - self._last_hf_api_ts
            if elapsed < self.min_spacing:
                time.sleep(self.min_spacing - elapsed)

    def fetch_bytes(self, url: str, timeout: float = 60.0, max_retries: int = 4) -> bytes:
        backoff = 2.0
        for attempt in range(max_retries + 1):
            self._sleep_if_needed(url)
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "ecommerce-agent-eval-builder/1.0"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if "datasets-server.huggingface.co" in url:
                        self._last_hf_api_ts = time.monotonic()
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if "datasets-server.huggingface.co" in url:
                    self._last_hf_api_ts = time.monotonic()
                if exc.code in (429, 503) and attempt < max_retries:
                    retry_after = exc.headers.get("Retry-After")
                    wait_s = float(retry_after) if retry_after and retry_after.isdigit() else backoff
                    time.sleep(max(wait_s, backoff))
                    backoff *= 2.0
                    continue
                raise
            except urllib.error.URLError:
                if attempt < max_retries:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                raise
        raise RuntimeError(f"Exhausted retries fetching {url}")

    def fetch_json(self, url: str, timeout: float = 30.0) -> dict:
        return json.loads(self.fetch_bytes(url, timeout=timeout).decode("utf-8"))


def load_ionio_rows(cache_dir: Path, offline: bool, fetcher: RateLimitedFetcher) -> list[dict]:
    cache_path = cache_dir / "ionio_train.jsonl"
    if cache_path.exists() and cache_path.stat().st_size > 1_000_000:
        lines = cache_path.read_text(encoding="utf-8").splitlines()
        return [json.loads(l) for l in lines if l.strip()]

    if offline:
        raise FileNotFoundError(f"--offline specified but cache missing: {cache_path}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        raw = fetcher.fetch_bytes(IONIO_RAW_URL, timeout=120.0)
        cache_path.write_bytes(raw)
        lines = raw.decode("utf-8").splitlines()
        return [json.loads(l) for l in lines if l.strip()]
    except Exception:
        # Fallback to HF Datasets Server /rows paginated
        rows: list[dict] = []
        offset = 0
        while True:
            url = f"{HF_ROWS_URL}&offset={offset}&length=100"
            data = fetcher.fetch_json(url)
            batch = [r["row"] for r in data.get("rows", [])]
            if not batch:
                break
            rows.extend(batch)
            offset += len(batch)
            if len(batch) < 100 or offset >= 11000:
                break
        with open(cache_path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        return rows


def load_esci_rows(cache_dir: Path, offline: bool, fetcher: RateLimitedFetcher) -> list[tuple[str, dict]]:
    cache_path = cache_dir / "esci_search_cache.json"
    if cache_path.exists() and cache_path.stat().st_size > 10_000:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        return [(item["probe_cat"], item["row"]) for item in raw]

    if offline:
        raise FileNotFoundError(f"--offline specified but cache missing: {cache_path}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    collected: list[dict] = []
    for query_str, target_cat in ESCI_PROBES:
        q_enc = urllib.parse.quote(query_str)
        splits = ["test", "train"] if target_cat == "kurtas" else ["test"]
        for split in splits:
            url = f"{ESCI_SEARCH_URL}&split={split}&query={q_enc}&offset=0&length=100"
            data = fetcher.fetch_json(url)
            for entry in data.get("rows", []):
                row = entry.get("row", {})
                if row.get("product_locale") == "us" and row.get("esci_label") == "Exact":
                    collected.append({"probe_cat": target_cat, "row": row})
    cache_path.write_text(json.dumps(collected, ensure_ascii=False), encoding="utf-8")
    return [(item["probe_cat"], item["row"]) for item in collected]


def normalize_colour(raw_col: object) -> str | None:
    if isinstance(raw_col, list):
        mapped = [normalize_colour(c) for c in raw_col]
        mapped = [c for c in mapped if c is not None]
        uniq = list(dict.fromkeys(mapped))
        if len(uniq) == 1:
            return uniq[0]
        return None
    if not isinstance(raw_col, str):
        return None
    c = raw_col.strip().lower()
    if not c:
        return None
    if c in CANON_COLOURS:
        return c
    if c in COLOUR_SYNONYMS:
        return COLOUR_SYNONYMS[c]
    for syn, canon in sorted(COLOUR_SYNONYMS.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        if syn in c:
            return canon
    for canon in sorted(CANON_COLOURS, key=lambda x: (-len(x), x)):
        if re.search(rf"\b{re.escape(canon)}\b", c):
            return canon
    return None


def normalize_size(raw_size: object, cat: str, valid_sizes: set[str]) -> str | None:
    if cat in SIZELESS_CATEGORIES:
        return None
    if isinstance(raw_size, dict):
        if "waist_in" in raw_size and cat == "jeans":
            raw_size = str(raw_size["waist_in"])
        else:
            return None
    if not isinstance(raw_size, (str, int, float)):
        return None
    s = str(raw_size).strip().lower()
    if not s or s in ("one size", "onesize", "os", "adjustable", "free", "free size"):
        return None
    s = re.sub(r"\b(uk|us|eu|size|waist|w|wide|regular|narrow)\b", "", s).strip()
    if s in SIZE_ALIASES:
        cand = SIZE_ALIASES[s]
        return cand if cand in valid_sizes else None
    if cat in FOOTWEAR_CATEGORIES:
        m = re.match(r"^(\d+)$", s)
        if m and m.group(1) in valid_sizes:
            return m.group(1)
        return None
    if cat == "jeans":
        m = re.match(r"^(\d{2})$", s)
        if m and m.group(1) in valid_sizes:
            return m.group(1)
        return None
    s_up = s.upper()
    return s_up if s_up in valid_sizes else None


def clean_boilerplate(text: str) -> str:
    # Strip trailing platform noise only if comma/dash separated at end
    t = re.sub(
        r"(?:,|\s-\s)\s*(?:free shipping|prime eligible|in stock|fast delivery|on sale)\s*$",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", t).strip()


def find_phrase_end_word_idx(words: list[str], phrase_tokens: list[str]) -> int | None:
    """Return 1-based inclusive end word index of phrase_tokens inside words."""
    if not phrase_tokens:
        return None
    cleaned = [re.sub(r"^[^\w₹]+|[^\w₹]+$", "", w.lower()) for w in words]
    stripped_price = [re.sub(r"(?:₹|/|-rupees|,-?)$", "", c.lstrip("₹")).replace(",", "") for c in cleaned]
    plen = len(phrase_tokens)
    p_low = [re.sub(r"^[^\w₹]+|[^\w₹]+$", "", p.lower()) for p in phrase_tokens]
    # Search from right to left so last mention wins (consistent with streaming)
    for start in range(len(cleaned) - plen, -1, -1):
        if cleaned[start : start + plen] == p_low:
            return start + plen
    if plen == 1:
        target = re.sub(r"(?:₹|/|-rupees)$", "", p_low[0].lstrip("₹")).replace(",", "")
        if target and (len(target) >= 3 or target.isdigit()):
            for idx in range(len(cleaned) - 1, -1, -1):
                if cleaned[idx] == target or stripped_price[idx] == target:
                    return idx + 1
    return None


def compute_honest_earliest(
    words: list[str],
    active_filters: dict,
    slot_end_idx: dict[str, int],
    target: str,
) -> int:
    for t in range(1, len(words) + 1):
        settled = {
            s: val
            for s, val in active_filters.items()
            if s in slot_end_idx and slot_end_idx[s] <= t
        }
        if settled:
            hits = search.search("", settled, k=10)
            if len(hits) == 1 and hits[0]["product_id"] == target:
                return t
    return len(words)


def verify_and_build_row(
    row_id: str,
    text: str,
    filters_full: dict,
    slot_end_idx: dict[str, int],
    target: str,
    tags: list[str],
) -> dict | None:
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    if not words:
        return None
    active = {k: v for k, v in filters_full.items() if v is not None}
    if not active:
        return None
    for pk in ("max_price", "min_price"):
        if pk in active and type(active[pk]) is not int:
            return None
    hits_empty = search.search("", active, k=10)
    if len(hits_empty) != 1 or hits_empty[0]["product_id"] != target:
        return None
    hits_text = search.search(text, active, k=10)
    if len(hits_text) != 1 or hits_text[0]["product_id"] != target:
        return None

    # Ensure every active slot has an accurate end_idx
    if set(slot_end_idx.keys()) != set(active.keys()):
        return None

    earliest = compute_honest_earliest(words, active, slot_end_idx, target)
    if not (1 <= earliest <= len(words)):
        return None

    return {
        "id": row_id,
        "text": text,
        "words": words,
        "filters": {
            "category": filters_full.get("category"),
            "colour": filters_full.get("colour"),
            "size": filters_full.get("size"),
            "brand": filters_full.get("brand"),
            "max_price": filters_full.get("max_price"),
            "min_price": filters_full.get("min_price"),
        },
        "target": target,
        "earliest": earliest,
        "tags": tags,
    }


def _pick_rounded_upper(p_price: int, next_p: int, rng: random.Random) -> int | None:
    # Choose a clean INR integer in [p_price, next_p - 1]
    candidates = []
    for step in (500, 100, 50):
        start = ((p_price + step - 1) // step) * step
        for v in range(start, next_p, step):
            if p_price <= v < next_p:
                candidates.append(v)
        if candidates:
            break
    if not candidates:
        mid = (p_price + next_p - 1) // 2
        return mid if p_price <= mid < next_p else None
    return rng.choice(candidates)


def _pick_rounded_lower(prev_p: int, p_price: int, rng: random.Random) -> int | None:
    candidates = []
    for step in (500, 100, 50):
        end = (p_price // step) * step
        for v in range(end, prev_p, -step):
            if prev_p < v <= p_price:
                candidates.append(v)
        if candidates:
            break
    if not candidates:
        mid = (prev_p + 1 + p_price) // 2
        return mid if prev_p < mid <= p_price else None
    return rng.choice(candidates)


def _format_upper_phrase(val: int, rng: random.Random) -> str:
    fmts = [
        f"under ₹{val:,}",
        f"under {val}",
        f"below Rs. {val}",
        f"max {val}",
        f"within ₹{val}",
        f"up to {val}",
    ]
    if val % 1000 == 0:
        fmts.append(f"under {val // 1000}k")
    elif val % 500 == 0 and val >= 1500:
        fmts.append(f"below {val / 1000:.1f}k")
    return rng.choice(fmts)


def _format_lower_phrase(val: int, rng: random.Random) -> str:
    fmts = [
        f"above ₹{val:,}",
        f"over {val}",
        f"at least {val}",
        f"starting from {val}",
        f"minimum {val}",
    ]
    return rng.choice(fmts)


def _format_range_phrase(lo: int, hi: int, rng: random.Random) -> str:
    fmts = [
        f"between {lo} and {hi}",
        f"from ₹{lo} to ₹{hi}",
        f"between ₹{lo:,} and ₹{hi:,}",
    ]
    return rng.choice(fmts)


def _resolve_price_bounds(
    cand_filters: dict,
    prod_price: int,
    price_mode: str | None,
    rng: random.Random,
) -> tuple[int | None, int | None] | None:
    siblings = search.search("", cand_filters, k=1000)
    prices = [p["price"] for p in siblings]
    if prices.count(prod_price) > 1:
        return None  # Same-price tie cannot be disambiguated by price alone

    uniq_prices = sorted(set(prices))
    idx = uniq_prices.index(prod_price)
    prev_p = uniq_prices[idx - 1] if idx > 0 else None
    next_p = uniq_prices[idx + 1] if idx + 1 < len(uniq_prices) else None

    if price_mode == "upper" and next_p is not None and prev_p is None:
        hi = _pick_rounded_upper(prod_price, next_p, rng)
        if hi is not None:
            return (None, hi)
    if price_mode == "lower" and prev_p is not None and next_p is None:
        lo = _pick_rounded_lower(prev_p, prod_price, rng)
        if lo is not None:
            return (lo, None)
    if price_mode == "upper" and next_p is not None:
        # Try upper alone first (only unique if prod_price is lowest)
        if prev_p is None:
            hi = _pick_rounded_upper(prod_price, next_p, rng)
            if hi is not None:
                return (None, hi)
    if price_mode == "lower" and prev_p is not None and next_p is None:
        lo = _pick_rounded_lower(prev_p, prod_price, rng)
        if lo is not None:
            return (lo, None)

    # Bracketing range or single-sided when at an extreme
    if prev_p is None and next_p is not None:
        hi = _pick_rounded_upper(prod_price, next_p, rng)
        return (None, hi) if hi is not None else None
    if next_p is None and prev_p is not None:
        lo = _pick_rounded_lower(prev_p, prod_price, rng)
        return (lo, None) if lo is not None else None
    if prev_p is not None and next_p is not None:
        lo = _pick_rounded_lower(prev_p, prod_price, rng)
        hi = _pick_rounded_upper(prod_price, next_p, rng)
        if lo is not None and hi is not None and lo <= prod_price <= hi:
            return (lo, hi)
    return None


def _replace_foreign_prices(text: str, price_phrase: str | None) -> tuple[str, bool]:
    """Replace USD/foreign price spans in-place with INR price_phrase if possible."""
    patterns = [
        r"\b(?:between|from)\s+\$?\d+(?:\.\d+)?\s*(?:and|to|-)\s*\$?\d+(?:\.\d+)?(?:\s*dollars?)?\b",
        r"\$\d+(?:\.\d+)?\s*[-–]\s*\$?\d+(?:\.\d+)?",
        r"\b(?:under|below|less than|within|max|up to|over|above|at least|min|around|about)\s+(?:\$\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:dollars?|usd|bucks))\b",
        r"\$\d+(?:\.\d+)?(?:\s*(?:or less|or under|plus|\+))?",
    ]
    replaced = False
    out = text
    for pat in patterns:
        if re.search(pat, out, flags=re.IGNORECASE):
            if price_phrase and not replaced:
                out = re.sub(pat, f" {price_phrase} ", out, count=1, flags=re.IGNORECASE)
                replaced = True
            else:
                out = re.sub(pat, " ", out, flags=re.IGNORECASE)
    out = re.sub(r"\s+", " ", out).strip(" ,")
    return out, replaced


def _replace_foreign_brands(
    text: str,
    brand_to_inject: str | None,
    excluded_brand_replacement: str | None,
    exc_brands: list[str],
) -> str:
    out = text
    # First replace excluded brand phrases like "no Nike", "not Nike or Adidas", "except Bose"
    if exc_brands and excluded_brand_replacement:
        for eb in sorted(exc_brands, key=lambda x: (-len(x), x)):
            eb_esc = re.escape(eb)
            out = re.sub(
                rf"\b(no|not|without|except|excluding)\s+{eb_esc}(?:\s+(?:or|and|nor)\s+[a-z0-9\-']+)?\b",
                rf"\1 {excluded_brand_replacement}",
                out,
                flags=re.IGNORECASE,
            )
            # Also catch any remaining standalone mention of an excluded brand
            out = re.sub(rf"\b{eb_esc}\b", excluded_brand_replacement, out, flags=re.IGNORECASE)
    # Replace remaining foreign brands (not in negation context)
    injected = False
    for fb in sorted(COMMON_FOREIGN_BRANDS, key=lambda x: (-len(x), x)):
        pat = re.compile(rf"\b{re.escape(fb)}\b", re.IGNORECASE)
        if pat.search(out):
            if brand_to_inject and not injected:
                out = pat.sub(brand_to_inject, out, count=1)
                injected = True
            else:
                out = pat.sub("", out)
    # Clean dangling "by " or "from " if brand removed
    out = re.sub(r"\b(by|from)\s*(?=(,|$|\bunder\b|\bbelow\b|\bin\b|\bwith\b))", "", out, flags=re.IGNORECASE)
    out = re.sub(r"\s+", " ", out).strip(" ,")
    return out


def _clean_dangling_connectors(text: str) -> str:
    out = re.sub(r"\s+,", ",", text)
    out = re.sub(r",\s*,+", ",", out)
    out = re.sub(r"\s+", " ", out).strip(" ,.-")
    return out


def _locate_slots(
    words: list[str],
    active: dict,
    prod: dict,
    price_phrases: list[str],
) -> dict[str, int] | None:
    end_idx: dict[str, int] = {}

    if "category" in active:
        cat = active["category"]
        # Try explicit category words or known synonyms present in query
        cat_cands = [cat.split()]
        if cat.endswith("s"):
            cat_cands.append([cat[:-1]])
        for k, v in PT_MAP.items():
            if v == cat:
                cat_cands.append(k.split())
        # Also common stems
        cat_cands.extend([["tee"], ["tees"], ["polo"], ["joggers"], ["sweatshirt"], ["loafers"], ["slides"], ["earbuds"], ["headset"], ["hat"], ["beanie"], ["kurti"], ["kurta"]])
        best = None
        for cand in cat_cands:
            idx = find_phrase_end_word_idx(words, cand)
            if idx is not None and (best is None or idx > best):
                best = idx
        if best is None:
            return None
        end_idx["category"] = best

    if "colour" in active:
        col = active["colour"]
        col_cands = [[col]]
        for syn, canon in COLOUR_SYNONYMS.items():
            if canon == col:
                col_cands.append(syn.split())
        best = None
        for cand in col_cands:
            idx = find_phrase_end_word_idx(words, cand)
            if idx is not None and (best is None or idx > best):
                best = idx
        if best is None:
            return None
        end_idx["colour"] = best

    if "brand" in active:
        idx = find_phrase_end_word_idx(words, prod["brand"].split())
        if idx is None:
            return None
        end_idx["brand"] = idx

    if "size" in active:
        sz = str(active["size"])
        sz_cands = [[sz], ["size", sz], [sz, "uk"], ["uk", sz], ["waist", sz]]
        for alias, canon in SIZE_ALIASES.items():
            if canon == sz:
                sz_cands.append(alias.split())
                sz_cands.append(["size"] + alias.split())
        best = None
        for cand in sz_cands:
            idx = find_phrase_end_word_idx(words, cand)
            if idx is not None and (best is None or idx > best):
                best = idx
        if best is None:
            return None
        end_idx["size"] = best

    if "min_price" in active and "max_price" in active:
        # Range phrase contains both numbers
        lo_v = active["min_price"]
        hi_v = active["max_price"]
        lo_s = str(lo_v)
        hi_s = str(hi_v)
        idx_lo = (
            find_phrase_end_word_idx(words, [lo_s])
            or find_phrase_end_word_idx(words, [f"₹{lo_v:,}"])
            or find_phrase_end_word_idx(words, [f"₹{lo_s}"])
        )
        idx_hi = (
            find_phrase_end_word_idx(words, [hi_s])
            or find_phrase_end_word_idx(words, [f"₹{hi_v:,}"])
            or find_phrase_end_word_idx(words, [f"₹{hi_s}"])
        )
        if idx_lo is None or idx_hi is None:
            for pp in price_phrases:
                idx_p = find_phrase_end_word_idx(words, pp.split())
                if idx_p is not None:
                    idx_lo = idx_lo or idx_p
                    idx_hi = idx_hi or idx_p
        if idx_lo is None or idx_hi is None:
            return None
        end_idx["min_price"] = idx_lo
        end_idx["max_price"] = idx_hi
    elif "max_price" in active:
        idx_p = None
        for pp in price_phrases:
            idx_p = find_phrase_end_word_idx(words, pp.split())
            if idx_p is not None:
                break
        if idx_p is None:
            return None
        end_idx["max_price"] = idx_p
    elif "min_price" in active:
        idx_p = None
        for pp in price_phrases:
            idx_p = find_phrase_end_word_idx(words, pp.split())
            if idx_p is not None:
                break
        if idx_p is None:
            return None
        end_idx["min_price"] = idx_p

    return end_idx


def ground_ionio(
    raw_rows: list[dict],
    catalogue: list[dict],
    cat_sizes: dict[str, set[str]],
    cat_brands: dict[str, list[str]],
    target_count: int,
    seed: int,
) -> list[dict]:
    rng = random.Random(seed)
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for p in catalogue:
        by_cat[p["category"]].append(p)

    # Pre-filter clean Ionio candidates
    candidates_by_cat: dict[str, list[dict]] = defaultdict(list)
    seen_queries: set[str] = set()
    for r in raw_rows:
        q = clean_boilerplate(r.get("query") or "")
        if not q or len(q.split()) < 2 or len(q.split()) > 26:
            continue
        q_key = q.lower()
        if q_key in seen_queries:
            continue
        if NOISE_HAZARD_RE.search(q) or NON_ENGLISH_RE.search(q):
            continue
        # Reject complex multi-price or non-integer weirdness
        if re.search(r"\b(two|three|both|set of|bundle|pack of)\b", q, re.IGNORECASE):
            continue
        try:
            ext = json.loads(r["extraction"]) if isinstance(r.get("extraction"), str) else (r.get("extraction") or {})
        except Exception:
            continue
        if not isinstance(ext, dict):
            continue

        pt = str(ext.get("product_type") or "").strip().lower()
        cat = PT_MAP.get(pt)
        if not cat:
            continue

        # Ensure query mentions category / synonym cleanly (skip if query doesn't even mention product)
        col = normalize_colour(ext.get("color") or ext.get("colors"))
        raw_col = ext.get("color") or ext.get("colors")
        if isinstance(raw_col, list) and len(raw_col) > 1 and col is None:
            continue

        size = normalize_size(ext.get("size"), cat, cat_sizes[cat])
        if cat not in SIZELESS_CATEGORIES:
            if re.search(r"\b\d+\.\d+\b|\binseam\b", q, re.IGNORECASE):
                continue
            if ext.get("size") and size is None:
                continue
        if size is None and re.search(
            r"\b(?:size|xs|small|medium|large|xl|xxl|2xl)\b", q, re.IGNORECASE
        ):
            continue

        # Price mode from extraction
        price_mode = None
        p_obj = ext.get("price")
        if ext.get("price_min") is not None and ext.get("price_max") is not None:
            price_mode = "range"
        elif ext.get("price_min") is not None:
            price_mode = "lower"
        elif ext.get("price_max") is not None:
            price_mode = "upper"
        elif isinstance(p_obj, dict):
            if p_obj.get("min") is not None and p_obj.get("max") is not None:
                price_mode = "range"
            elif p_obj.get("min") is not None:
                price_mode = "lower"
            elif p_obj.get("max") is not None:
                price_mode = "upper"
        elif p_obj is not None:
            price_mode = "upper"

        # Also check query text for "above/over/at least/under/below/between"
        if price_mode is None:
            if re.search(r"\b(between|from\s+\$?\d+.*?\bto\b)\b", q, re.IGNORECASE):
                price_mode = "range"
            elif re.search(r"\b(over|above|at least|min|minimum)\s+\$?\d+", q, re.IGNORECASE):
                price_mode = "lower"
            elif re.search(r"\b(under|below|less than|within|max|up to)\s+\$?\d+|\$\d+", q, re.IGNORECASE):
                price_mode = "upper"

        # Exclusions
        def _as_list(v: object) -> list[str]:
            if isinstance(v, list):
                return [str(x).strip().lower() for x in v if x]
            if isinstance(v, str) and v.strip():
                return [v.strip().lower()]
            return []

        exc_cols = [c for c in (normalize_colour(x) for x in _as_list(ext.get("color_excluded"))) if c]
        exc_mats = [m for m in _as_list(ext.get("material_excluded")) if m in KNOWN_MATERIALS]
        exc_brands = _as_list(ext.get("brand_excluded"))

        pos_kw = []
        for k in ("material", "fit", "pattern"):
            val = ext.get(k)
            if isinstance(val, str) and val.strip():
                pos_kw.append(val.strip().lower())
            elif isinstance(val, list):
                pos_kw.extend(str(x).strip().lower() for x in val if x)
        if isinstance(ext.get("keywords"), list):
            pos_kw.extend(str(x).strip().lower() for x in ext["keywords"] if x)

        raw_brand = ext.get("brand") or ext.get("brands")
        has_brand_mention = bool(raw_brand) or any(
            re.search(rf"\b{re.escape(fb)}\b", q, re.IGNORECASE) for fb in COMMON_FOREIGN_BRANDS
        )

        # Priority score: prefer negations, min_price/range, style modifiers
        prio = 0
        if exc_cols or exc_mats or exc_brands:
            prio += 4
        if price_mode in ("lower", "range"):
            prio += 3
        if pos_kw:
            prio += 1
        if not has_brand_mention:
            prio += 1

        seen_queries.add(q_key)
        candidates_by_cat[cat].append({
            "query": q,
            "cat": cat,
            "colour": col,
            "size": size,
            "price_mode": price_mode,
            "exc_cols": exc_cols,
            "exc_mats": exc_mats,
            "exc_brands": exc_brands,
            "pos_kw": pos_kw,
            "has_brand_mention": has_brand_mention,
            "prio": prio,
        })

    # Sort each category deterministically (higher prio first, then seeded shuffle within tier)
    for cat in candidates_by_cat:
        rng.shuffle(candidates_by_cat[cat])
        candidates_by_cat[cat].sort(key=lambda x: -x["prio"])

    # Round-robin across categories present in Ionio
    used_products: Counter[str] = Counter()
    emitted: list[dict] = []
    avail_cats = [c for c in ALL_CATEGORIES if candidates_by_cat[c]]
    cat_idx = {c: 0 for c in avail_cats}

    def try_ground(cand: dict, idx_num: int) -> dict | None:
        cat = cand["cat"]
        pool = []
        for p in by_cat[cat]:
            if cand["colour"] and p["colour"].lower() != cand["colour"]:
                continue
            if cand["size"] and p["size"].upper() != cand["size"]:
                continue
            if p["colour"].lower() in cand["exc_cols"]:
                continue
            hay = (p["title"] + " " + p["description"]).lower()
            if any(re.search(rf"\b{re.escape(m)}\b", hay) for m in cand["exc_mats"]):
                continue
            overlap = sum(1 for kw in cand["pos_kw"] if kw in hay)
            pool.append((overlap, -used_products[p["product_id"]], rng.random(), p))
        if not pool:
            return None
        pool.sort(key=lambda x: (-x[0], -x[1], x[2]))

        for _, _, _, prod in pool[:8]:
            text = cand["query"]
            # Handle excluded brand rewrite if any
            excl_brand_repl = None
            if cand["exc_brands"]:
                other_brands = [b for b in cat_brands[cat] if b != prod["brand"]]
                if other_brands:
                    excl_brand_repl = rng.choice(other_brands)
                else:
                    continue

            # Tier 1: try without adding a brand unless source query had a brand mention
            filters: dict[str, object] = {"category": cat}
            if cand["colour"]:
                filters["colour"] = cand["colour"]
            if cand["size"]:
                filters["size"] = cand["size"]

            added_colour = False
            added_size = False
            added_brand = False

            # Check if query had foreign brand
            if cand["has_brand_mention"]:
                filters["brand"] = prod["brand"]
                added_brand = True

            # Check uniqueness
            hits = search.search("", filters, k=10)
            price_phrases: list[str] = []
            lo_p = hi_p = None

            if len(hits) > 1 and cand["price_mode"]:
                res = _resolve_price_bounds(filters, prod["price"], cand["price_mode"], rng)
                if res is not None:
                    lo_p, hi_p = res
                    if lo_p is not None:
                        filters["min_price"] = lo_p
                    if hi_p is not None:
                        filters["max_price"] = hi_p

            hits = search.search("", filters, k=10)
            # Tier 2 minimal disambiguation
            if len(hits) > 1 and "colour" not in filters and not cand["exc_cols"]:
                filters["colour"] = prod["colour"]
                added_colour = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and "size" not in filters and prod["size"] and cat not in SIZELESS_CATEGORIES:
                filters["size"] = prod["size"]
                added_size = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and "brand" not in filters:
                filters["brand"] = prod["brand"]
                added_brand = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and ("min_price" not in filters and "max_price" not in filters):
                res = _resolve_price_bounds(filters, prod["price"], cand["price_mode"] or "upper", rng)
                if res is not None:
                    lo_p, hi_p = res
                    if lo_p is not None:
                        filters["min_price"] = lo_p
                    if hi_p is not None:
                        filters["max_price"] = hi_p
                    hits = search.search("", filters, k=10)

            if len(hits) != 1 or hits[0]["product_id"] != prod["product_id"]:
                continue

            # Rewrite foreign brands & prices in text
            text = _replace_foreign_brands(
                text,
                prod["brand"] if added_brand else None,
                excl_brand_repl,
                cand["exc_brands"],
            )
            if added_brand and not re.search(rf"\b{re.escape(prod['brand'])}\b", text, re.IGNORECASE):
                text = f"{text} by {prod['brand']}"

            if lo_p is not None and hi_p is not None:
                pp = _format_range_phrase(lo_p, hi_p, rng)
            elif hi_p is not None:
                pp = _format_upper_phrase(hi_p, rng)
            elif lo_p is not None:
                pp = _format_lower_phrase(lo_p, rng)
            else:
                pp = None

            text, replaced_price = _replace_foreign_prices(text, pp)
            if pp is not None:
                price_phrases.append(pp)
                if not replaced_price:
                    text = f"{text} {pp}"

            if added_colour and not re.search(rf"\b{re.escape(prod['colour'])}\b", text, re.IGNORECASE):
                text = f"{text} in {prod['colour']}"
            if added_size:
                if re.search(r"\b(?:size|uk|us|waist)\s+\S+|\b(?:xs|xl|xxl|small|medium|large)\b", text, re.IGNORECASE):
                    continue
                sz = prod["size"]
                text_no_poss = re.sub(r"['’]s\b", "", text, flags=re.IGNORECASE)
                if not re.search(rf"(?<![\w\-]){re.escape(sz)}(?![\w\-])", text_no_poss, re.IGNORECASE):
                    text = f"{text} size {sz}"

            text = _clean_dangling_connectors(text)
            words = text.split()
            if not (2 <= len(words) <= 32):
                continue

            # Verify category is discoverable in text
            slot_end_idx = _locate_slots(words, filters, prod, price_phrases)
            if slot_end_idx is None:
                continue

            tags = ["external_ionio"]
            if cand["exc_mats"]:
                tags.append("material_negation")
            if cand["exc_cols"]:
                tags.append("colour_negation")
            if cand["exc_brands"]:
                tags.append("brand_negation")
            if "min_price" in filters:
                tags.append("min_price")
            if cand["pos_kw"]:
                tags.append("style_modifier")
            if "brand" not in filters:
                tags.append("unbranded")

            row = verify_and_build_row(
                f"ext-ionio-{idx_num:04d}",
                text,
                filters,
                slot_end_idx,
                prod["product_id"],
                tags,
            )
            if row is not None:
                used_products[prod["product_id"]] += 1
                return row
        return None

    # First pass: take up to target_count // len(avail_cats) + 2 per category round-robin
    stalled = 0
    while len(emitted) < target_count and stalled < len(avail_cats):
        stalled = 0
        for cat in avail_cats:
            if len(emitted) >= target_count:
                break
            cands = candidates_by_cat[cat]
            picked = False
            while cat_idx[cat] < len(cands):
                c = cands[cat_idx[cat]]
                cat_idx[cat] += 1
                row = try_ground(c, len(emitted) + 1)
                if row is not None:
                    emitted.append(row)
                    picked = True
                    break
            if not picked:
                stalled += 1

    return emitted


def ground_esci(
    raw_esci: list[tuple[str, dict]],
    catalogue: list[dict],
    cat_sizes: dict[str, set[str]],
    target_count: int,
    seed: int,
) -> list[dict]:
    rng = random.Random(seed + 1000)
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for p in catalogue:
        by_cat[p["category"]].append(p)

    # Deduplicate by normalized query text
    seen_q: set[str] = set()
    by_probe_cat: dict[str, list[dict]] = defaultdict(list)
    for probe_cat, row in raw_esci:
        q = clean_boilerplate(row.get("query") or "")
        if not q or len(q.split()) < 2 or len(q.split()) > 18:
            continue
        qk = q.lower()
        if qk in seen_q:
            continue
        if NOISE_HAZARD_RE.search(q) or NON_ENGLISH_RE.search(q):
            continue
        # Verify query explicitly refers to probe_cat (avoid graphic tee / t-shirt dress false positives)
        if probe_cat == "shirts" and re.search(r"\b(?:t-?shirt|shirt)\s+dress\b|\bt-?shirt\b", qk):
            continue
        cues = ESCI_CAT_CUES.get(probe_cat, ())
        if not any(re.search(rf"\b{re.escape(c)}\b", qk) for c in cues):
            continue
        # Skip queries with multiple colours, half-sizes, or negation words we didn't parse
        if re.search(r"\b(no|not|without|except|or|pack|packs|set)\b|\b\d+\.\d+\b", qk):
            continue
        seen_q.add(qk)
        by_probe_cat[probe_cat].append({
            "query": q,
            "cat": probe_cat,
            "p_color": row.get("product_color"),
            "p_brand": row.get("product_brand"),
        })

    for cat in by_probe_cat:
        rng.shuffle(by_probe_cat[cat])

    used_products: Counter[str] = Counter()
    emitted: list[dict] = []
    avail_cats = [c for c in ALL_CATEGORIES if by_probe_cat[c]]
    cat_idx = {c: 0 for c in avail_cats}

    def try_ground_esci(cand: dict, idx_num: int) -> dict | None:
        cat = cand["cat"]
        q = cand["query"]
        qk = q.lower()

        # Detect colour in query text or product_color
        q_col = None
        for c in sorted(CANON_COLOURS | set(COLOUR_SYNONYMS.keys()), key=lambda x: (-len(x), x)):
            if re.search(rf"\b{re.escape(c)}\b", qk):
                q_col = normalize_colour(c)
                break
        if q_col is None and cand["p_color"]:
            q_col = normalize_colour(cand["p_color"])

        # Detect size in query text
        q_size = None
        m_sz = re.search(r"\b(?:size\s+)?(xs|s|m|l|xl|xxl|2xl|small|medium|large|\d{1,2})\b", qk)
        if m_sz:
            q_size = normalize_size(m_sz.group(1), cat, cat_sizes[cat])

        # Detect price intent in query
        price_mode = None
        if re.search(r"\b(under|below|less than|within|max)\s+\$?\d+|\$\d+", qk):
            price_mode = "upper"
        elif re.search(r"\b(above|over|at least)\s+\$?\d+", qk):
            price_mode = "lower"

        pool = []
        for p in by_cat[cat]:
            if q_col and p["colour"].lower() != q_col:
                continue
            if q_size and p["size"].upper() != q_size:
                continue
            pool.append((-used_products[p["product_id"]], rng.random(), p))
        if not pool:
            return None
        pool.sort(key=lambda x: (-x[0], x[1]))

        for _, _, prod in pool[:8]:
            text = q
            has_foreign_brand = any(
                re.search(rf"\b{re.escape(fb)}\b", text, re.IGNORECASE)
                for fb in COMMON_FOREIGN_BRANDS
            )
            if cand["p_brand"] and isinstance(cand["p_brand"], str):
                pb = cand["p_brand"].strip()
                if pb and len(pb) >= 3 and re.search(rf"\b{re.escape(pb)}\b", text, re.IGNORECASE):
                    has_foreign_brand = True
                    text = re.sub(rf"\b{re.escape(pb)}\b", prod["brand"], text, flags=re.IGNORECASE)

            filters: dict[str, object] = {"category": cat}
            added_colour = False
            added_size = False
            added_brand = False

            if q_col and re.search(rf"\b{re.escape(q_col)}\b", text, re.IGNORECASE):
                filters["colour"] = prod["colour"]
            elif q_col:
                filters["colour"] = prod["colour"]
                added_colour = True

            if q_size:
                filters["size"] = prod["size"]

            if has_foreign_brand:
                filters["brand"] = prod["brand"]
                added_brand = True

            hits = search.search("", filters, k=10)
            lo_p = hi_p = None
            price_phrases: list[str] = []

            if len(hits) > 1 and price_mode:
                res = _resolve_price_bounds(filters, prod["price"], price_mode, rng)
                if res is not None:
                    lo_p, hi_p = res
                    if lo_p is not None:
                        filters["min_price"] = lo_p
                    if hi_p is not None:
                        filters["max_price"] = hi_p
                    hits = search.search("", filters, k=10)

            if len(hits) > 1 and "colour" not in filters:
                filters["colour"] = prod["colour"]
                added_colour = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and "size" not in filters and prod["size"] and cat not in SIZELESS_CATEGORIES:
                filters["size"] = prod["size"]
                added_size = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and "brand" not in filters:
                filters["brand"] = prod["brand"]
                added_brand = True
                hits = search.search("", filters, k=10)
            if len(hits) > 1 and ("min_price" not in filters and "max_price" not in filters):
                res = _resolve_price_bounds(filters, prod["price"], price_mode or "upper", rng)
                if res is not None:
                    lo_p, hi_p = res
                    if lo_p is not None:
                        filters["min_price"] = lo_p
                    if hi_p is not None:
                        filters["max_price"] = hi_p
                    hits = search.search("", filters, k=10)

            if len(hits) != 1 or hits[0]["product_id"] != prod["product_id"]:
                continue

            if has_foreign_brand:
                text = _replace_foreign_brands(text, prod["brand"], None, [])
            if added_brand and not re.search(rf"\b{re.escape(prod['brand'])}\b", text, re.IGNORECASE):
                text = f"{text} {prod['brand']}"

            if lo_p is not None and hi_p is not None:
                pp = _format_range_phrase(lo_p, hi_p, rng)
            elif hi_p is not None:
                pp = _format_upper_phrase(hi_p, rng)
            elif lo_p is not None:
                pp = _format_lower_phrase(lo_p, rng)
            else:
                pp = None

            text, replaced_price = _replace_foreign_prices(text, pp)
            if pp is not None:
                price_phrases.append(pp)
                if not replaced_price:
                    text = f"{text} {pp}"

            if added_colour and not re.search(rf"\b{re.escape(prod['colour'])}\b", text, re.IGNORECASE):
                text = f"{text} in {prod['colour']}"
            if added_size:
                if re.search(r"\b(?:size|uk|us|waist)\s+\S+|\b(?:xs|xl|xxl|small|medium|large)\b", text, re.IGNORECASE):
                    continue
                sz = prod["size"]
                text_no_poss = re.sub(r"['’]s\b", "", text, flags=re.IGNORECASE)
                if not re.search(rf"(?<![\w\-]){re.escape(sz)}(?![\w\-])", text_no_poss, re.IGNORECASE):
                    text = f"{text} size {sz}"

            text = _clean_dangling_connectors(text)
            words = text.split()
            if not (2 <= len(words) <= 24):
                continue

            slot_end_idx = _locate_slots(words, filters, prod, price_phrases)
            if slot_end_idx is None:
                continue

            tags = ["external_esci"]
            if "brand" not in filters:
                tags.append("unbranded")
            if "min_price" in filters:
                tags.append("min_price")

            row = verify_and_build_row(
                f"ext-esci-{idx_num:04d}",
                text,
                filters,
                slot_end_idx,
                prod["product_id"],
                tags,
            )
            if row is not None:
                used_products[prod["product_id"]] += 1
                return row
        return None

    stalled = 0
    while len(emitted) < target_count and stalled < len(avail_cats):
        stalled = 0
        for cat in avail_cats:
            if len(emitted) >= target_count:
                break
            cands = by_probe_cat[cat]
            picked = False
            while cat_idx[cat] < len(cands):
                c = cands[cat_idx[cat]]
                cat_idx[cat] += 1
                row = try_ground_esci(c, len(emitted) + 1)
                if row is not None:
                    emitted.append(row)
                    picked = True
                    break
            if not picked:
                stalled += 1

    return emitted


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build external real-world evaluation JSONL suites.")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--ionio-count", type=int, default=180)
    ap.add_argument("--esci-count", type=int, default=100)
    ap.add_argument("--ionio-out", default="data/external_ionio.jsonl")
    ap.add_argument("--esci-out", default="data/external_esci.jsonl")
    ap.add_argument(
        "--cache-dir",
        default=str(Path.home() / ".cache" / "ecommerce_agent_external"),
    )
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()

    catalogue = search.load_catalogue()
    cat_sizes: dict[str, set[str]] = defaultdict(set)
    cat_brands: dict[str, set[str]] = defaultdict(set)
    for p in catalogue:
        if p["size"]:
            cat_sizes[p["category"]].add(p["size"].upper())
        if p["brand"]:
            cat_brands[p["category"]].add(p["brand"])
    cat_brands_list = {k: sorted(v) for k, v in cat_brands.items()}

    cache_dir = Path(args.cache_dir).expanduser().resolve()
    fetcher = RateLimitedFetcher(min_spacing=0.65)

    ionio_raw = load_ionio_rows(cache_dir, args.offline, fetcher)
    ionio_rows = ground_ionio(
        ionio_raw,
        catalogue,
        cat_sizes,
        cat_brands_list,
        target_count=args.ionio_count,
        seed=args.seed,
    )

    esci_raw = load_esci_rows(cache_dir, args.offline, fetcher)
    esci_rows = ground_esci(
        esci_raw,
        catalogue,
        cat_sizes,
        target_count=args.esci_count,
        seed=args.seed,
    )

    ionio_out = Path(args.ionio_out)
    if not ionio_out.is_absolute():
        ionio_out = REPO_ROOT / ionio_out
    esci_out = Path(args.esci_out)
    if not esci_out.is_absolute():
        esci_out = REPO_ROOT / esci_out

    write_jsonl(ionio_out, ionio_rows)
    write_jsonl(esci_out, esci_rows)

    ionio_cats = Counter(r["filters"]["category"] for r in ionio_rows)
    esci_cats = Counter(r["filters"]["category"] for r in esci_rows)
    combined_cats = set(ionio_cats) | set(esci_cats)
    print(f"Wrote {len(ionio_rows)} rows to {ionio_out} ({len(ionio_cats)} categories)")
    print(f"Wrote {len(esci_rows)} rows to {esci_out} ({len(esci_cats)} categories)")
    print(f"Combined external category coverage: {len(combined_cats)}/16")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
