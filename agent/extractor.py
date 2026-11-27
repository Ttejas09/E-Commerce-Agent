"""Streaming Incremental Extractor with safe fuzzy matching, expanded synonyms,
catalogue grounding (category-brand & category-size mutual inference),
and generalized structural closure detection.
"""

import sys
from pathlib import Path
import re
from typing import Optional, List, Dict, Tuple, Set, Any

_AGENT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _AGENT_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_AGENT_DIR))

try:
    from agent.catalogue_index import (
        CATEGORIES, BRANDS, BRANDS_LOWER, COLOURS, ALL_SIZES, CATEGORY_SIZES,
        BRAND_CATEGORIES, BRAND_EXCLUSIVE_CATEGORY, SIZE_EXCLUSIVE_CATEGORY
    )
    from agent.filters import FilterState, FilterValue
    from agent.config import CORRECTION_COOLDOWN, FUZZY_MIN_LEN
except (ImportError, ModuleNotFoundError):
    from catalogue_index import (
        CATEGORIES, BRANDS, BRANDS_LOWER, COLOURS, ALL_SIZES, CATEGORY_SIZES,
        BRAND_CATEGORIES, BRAND_EXCLUSIVE_CATEGORY, SIZE_EXCLUSIVE_CATEGORY
    )
    from filters import FilterState, FilterValue
    from config import CORRECTION_COOLDOWN, FUZZY_MIN_LEN


def levenshtein_1(s1: str, s2: str) -> bool:
    """Returns True if edit distance between s1 and s2 is <= 1."""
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


# Number maps
ENGLISH_NUMBERS = {
    'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
    'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
    'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}

HINDI_NUMBERS = {
    'ek': 1, 'do': 2, 'teen': 3, 'tin': 3,
    'chaar': 4, 'char': 4, 'paanch': 5, 'panch': 5,
    'chhah': 6, 'chhe': 6, 'che': 6,
    'saat': 7, 'sat': 7, 'aath': 8, 'ath': 8,
    'nau': 9, 'das': 10, 'gyarah': 11, 'baarah': 12, 'barah': 12,
    'pandrah': 15, 'pandra': 15, 'satrah': 17, 'satra': 17,
    'bees': 20, 'tees': 30, 'chaalis': 40, 'pachaas': 50,
    'saath': 60, 'sattar': 70, 'assi': 80, 'nabbe': 90,
    'sau': 100, 'so': 100, 'hazaar': 1000, 'hazar': 1000,
}

MULTI_WORD_CATEGORIES = [
    (['casual', 'shoes'], 'sneakers'),
    (['formal', 'shoes'], 'sneakers'),
    (['formal', 'shoe'], 'sneakers'),
    (['running', 'shoes'], 'running shoes'),
    (['running', 'sneakers'], 'running shoes'),
    (['running', 'shoe'], 'running shoes'),
    (['jogging', 'shoes'], 'running shoes'),
    (['sport', 'shoes'], 'running shoes'),
    (['sports', 'shoes'], 'running shoes'),
    (['casual', 'sneakers'], 'sneakers'),
    (['track', 'pants'], 'track pants'),
    (['track', 'pant'], 'track pants'),
    (['hooded', 'sweatshirt'], 'hoodies'),
    (['pair', 'of', 'jeans'], 'jeans'),
    (['wrist', 'watch'], 'watches'),
    (['wrist', 'accessory'], 'watches'),
    (['t', 'shirt'], 't-shirts'),
    (['t', 'shirts'], 't-shirts'),
    (['bag', 'pack'], 'backpacks'),
    (['bag', 'packs'], 'backpacks'),
    (['flip', 'flops'], 'sandals'),
    (['ethnic', 'wear'], 'kurtas'),
    (['polo', 't', 'shirt'], 't-shirts'),
    (['polo', 't', 'shirts'], 't-shirts'),
    (['polo', 'shirt'], 't-shirts'),
    (['polo', 'shirts'], 't-shirts'),
    (['polo', 'tshirt'], 't-shirts'),
    (['polo', 'tshirts'], 't-shirts'),
    (['polo', 'tee'], 't-shirts'),
    (['polo', 'tees'], 't-shirts'),
    (['denim', 'jacket'], 'jackets'),
    (['denim', 'jackets'], 'jackets'),
    (['denim', 'shirt'], 'shirts'),
    (['denim', 'shirts'], 'shirts'),
    (['denim', 'jeans'], 'jeans'),
    (['denim', 'pant'], 'jeans'),
    (['denim', 'pants'], 'jeans'),
    (['leather', 'jacket'], 'jackets'),
    (['leather', 'jackets'], 'jackets'),
    (['leather', 'wallet'], 'wallets'),
    (['leather', 'wallets'], 'wallets'),
    (['leather', 'shoes'], 'sneakers'),
    (['bomber', 'jacket'], 'jackets'),
    (['bomber', 'jackets'], 'jackets'),
    (['puffer', 'jacket'], 'jackets'),
    (['puffer', 'jackets'], 'jackets'),
    (['quilted', 'jacket'], 'jackets'),
    (['quilted', 'jackets'], 'jackets'),
    (['fleece', 'hoodie'], 'hoodies'),
    (['fleece', 'hoodies'], 'hoodies'),
    (['corduroy', 'cap'], 'caps'),
    (['corduroy', 'caps'], 'caps'),
    (['corduroy', 'shirt'], 'shirts'),
    (['corduroy', 'shirts'], 'shirts'),
    (['corduroy', 'jacket'], 'jackets'),
    (['corduroy', 'jackets'], 'jackets'),
    (['canvas', 'sneakers'], 'sneakers'),
    (['canvas', 'sneaker'], 'sneakers'),
    (['canvas', 'shoes'], 'sneakers'),
    (['canvas', 'shoe'], 'sneakers'),
    (['suede', 'sneakers'], 'sneakers'),
    (['suede', 'sneaker'], 'sneakers'),
    (['suede', 'shoes'], 'sneakers'),
    (['suede', 'shoe'], 'sneakers'),
    (['linen', 'shirt'], 'shirts'),
    (['linen', 'shirts'], 'shirts'),
    (['cotton', 'kurta'], 'kurtas'),
    (['cotton', 'kurtas'], 'kurtas'),
    (['silk', 'kurta'], 'kurtas'),
    (['silk', 'kurtas'], 'kurtas'),
    (['chikankari', 'kurta'], 'kurtas'),
    (['chikankari', 'kurtas'], 'kurtas'),
    (['shirt', 'dress'], 'dresses'),
    (['shirt', 'dresses'], 'dresses'),
    (['midi', 'dress'], 'dresses'),
    (['midi', 'dresses'], 'dresses'),
    (['card', 'holder'], 'wallets'),
    (['card', 'holders'], 'wallets'),
    (['bifold', 'wallet'], 'wallets'),
    (['bifold', 'wallets'], 'wallets'),
    (['trifold', 'wallet'], 'wallets'),
    (['trifold', 'wallets'], 'wallets'),
    (['analog', 'watch'], 'watches'),
    (['analog', 'watches'], 'watches'),
    (['digital', 'watch'], 'watches'),
    (['digital', 'watches'], 'watches'),
]

SINGLE_WORD_CATEGORIES = {
    'sneakers': 'sneakers', 'sneaker': 'sneakers', 'kicks': 'sneakers', 'trainers': 'sneakers', 'trainer': 'sneakers', 'loafers': 'sneakers', 'loafer': 'sneakers', 'cleats': 'running shoes',
    'sandals': 'sandals', 'sandal': 'sandals', 'slides': 'sandals', 'floaters': 'sandals', 'chappal': 'sandals', 'chappals': 'sandals', 'slippers': 'sandals', 'flip-flops': 'sandals', 'flipflops': 'sandals', 'sandels': 'sandals',
    'hoodies': 'hoodies', 'hoodie': 'hoodies', 'hoody': 'hoodies', 'sweatshirt': 'hoodies', 'sweatshirts': 'hoodies', 'pullover': 'hoodies',
    'jackets': 'jackets', 'jacket': 'jackets', 'windbreaker': 'jackets', 'windbreakers': 'jackets', 'coat': 'jackets', 'blazer': 'jackets', 'outerwear': 'jackets', 'outerwears': 'jackets',
    'jeans': 'jeans', 'jean': 'jeans', 'denims': 'jeans', 'chinos': 'jeans',
    'kurtas': 'kurtas', 'kurta': 'kurtas', 'kurti': 'kurtas', 'kurties': 'kurtas',
    'dresses': 'dresses', 'dress': 'dresses',
    'caps': 'caps', 'cap': 'caps', 'hat': 'caps', 'beanie': 'caps',
    'backpacks': 'backpacks', 'backpack': 'backpacks', 'rucksack': 'backpacks', 'baig': 'backpacks', 'bag': 'backpacks', 'pack': 'backpacks',
    'wallets': 'wallets', 'wallet': 'wallets', 'purse': 'wallets',
    'watches': 'watches', 'watch': 'watches', 'wristwatch': 'watches', 'ghadi': 'watches', 'timepiece': 'watches', 'chronograph': 'watches',
    'headphones': 'headphones', 'headphone': 'headphones', 'headset': 'headphones', 'earphones': 'headphones', 'earphone': 'headphones', 'earbuds': 'headphones', 'earbud': 'headphones', 'airpods': 'headphones',
    'shirts': 'shirts', 'shirt': 'shirts',
    'trackpants': 'track pants', 'joggers': 'track pants', 'lower': 'track pants', 'lowers': 'track pants', 'trousers': 'track pants', 'trouser': 'track pants', 'pajama': 'track pants', 'pajamas': 'track pants', 'bottoms': 'track pants', 'trackies': 'track pants',
    'tshirt': 't-shirts', 'tshirts': 't-shirts', 'tee': 't-shirts', 'tees': 't-shirts', 't-shirt': 't-shirts', 't-shirts': 't-shirts', 'polo': 't-shirts', 'polos': 't-shirts', 'top': 't-shirts',
    'runners': 'running shoes',
    'joota': 'sneakers', 'joote': 'sneakers', 'juta': 'sneakers', 'jute': 'sneakers',
    'shoes': 'sneakers', 'shoe': 'sneakers', 'footwear': 'sneakers',
    'pants': 'track pants', 'pant': 'track pants',
}

MULTI_WORD_BRANDS = [
    (['kesar', 'loom'], 'Kesar Loom'),
]

COMPOUND_COLOURS = [
    (['navy', 'blue'], 'navy'),
    (['olive', 'green'], 'olive'),
    (['dark', 'blue'], 'navy'),
    (['deep', 'blue'], 'navy'),
    (['sky', 'blue'], 'blue'),
    (['light', 'blue'], 'blue'),
    (['dark', 'grey'], 'grey'),
    (['dark', 'gray'], 'grey'),
    (['light', 'grey'], 'grey'),
    (['light', 'gray'], 'grey'),
    (['off', 'white'], 'white'),
]

HINDI_COLOURS = {
    'kaala', 'kala', 'safed', 'neela', 'nila', 'laal', 'lal',
    'hara', 'peela', 'pila', 'bhoora', 'bhura', 'gulabi',
}

COLOUR_MAP = {
    'gray': 'grey',
    'charcoal': 'grey',
    'slate': 'grey',
    'ash': 'grey',
    'golden': 'gold',
    'cream': 'beige',
    'ivory': 'white',
    'off-white': 'white',
    'offwhite': 'white',
    'burgundy': 'maroon',
    'wine': 'maroon',
    'cherry': 'maroon',
    'crimson': 'red',
    'scarlet': 'red',
    'ruby': 'red',
    'mustard': 'yellow',
    'amber': 'yellow',
    'ochre': 'yellow',
    'khaki': 'tan',
    'camel': 'brown',
    'coffee': 'brown',
    'chocolate': 'brown',
    'teal': 'blue',
    'cyan': 'blue',
    'turquoise': 'blue',
    'sky': 'blue',
    'indigo': 'navy',
    'darkblue': 'navy',
    'magenta': 'pink',
    'rose': 'pink',
    'peach': 'pink',
    'salmon': 'pink',
    'emerald': 'green',
    'mint': 'green',
    'forest': 'green',
    'moss': 'green',
    'kaala': 'black', 'kala': 'black',
    'safed': 'white',
    'neela': 'blue', 'nila': 'blue',
    'laal': 'red', 'lal': 'red',
    'hara': 'green',
    'peela': 'yellow', 'pila': 'yellow',
    'bhoora': 'brown', 'bhura': 'brown',
    'gulabi': 'pink',
}

SIZE_HOMOPHONES = {
    'too': '2', 'to': '2',
    'for': '4', 'fore': '4',
    'ate': '8',
    'won': '1',
}

NEGATION_WORDS = {
    'not', 'dont', "don't", 'except', 'excluding', 'without', 'neither', 'nor', 'bina'
}

SIZE_WORDS = {
    'extra small': 'XS', 'extra-small': 'XS', 'xs': 'XS',
    'small': 'S', 's': 'S',
    'medium': 'M', 'm': 'M',
    'large': 'L', 'l': 'L',
    'extra large': 'XL', 'extra-large': 'XL', 'xl': 'XL',
    'double extra large': 'XXL', 'double xl': 'XXL', '2xl': 'XXL', 'xxl': 'XXL',
    'xxs': 'XXS',
}

UNIVERSAL_CLOSURE_WORDS = {
    'please', 'thanks', 'thank', 'chahiye', 'milega', 'dikhao', 'dikhaiye', 'batao', 'help'
}

CLOSURE_PHRASES = [
    ['have', 'it'],
    ['hai', 'kya'],
    ['this', 'week'],
    ['too', 'flashy'],
    ['thank', 'you'],
    ['if', 'you'],
    ['need', 'it'],
    ['want', 'it'],
    ['nothing', 'too'],
    ['as', 'a'],
    ['for', 'a'],
    ['for', 'the'],
    ['for', 'my'],
]

CORRECTION_SIGNALS = {
    'oops', 'sorry', 'wait', 'actually', 'instead', 'nahi', 'galti',
    'mean', 'meant', 'change', 'rather', 'matlab', 'make', 'badal'
}

STOPWORDS = {
    'i', 'me', 'my', 'the', 'a', 'an', 'is', 'it', 'in', 'to', 'for', 'of', 'and', 'or',
    'do', 'you', 'have', 'any', 'can', 'find', 'get', 'want', 'need', 'show', 'looking',
    'something', 'one', 'with', 'that', 'this', 'some', 'if', 'too', 'also', 'just',
    'like', 'im', "i'm", 'hey', 'hi', 'hello', 'nothing', 'your', 'please', 'thanks',
    'thank', 'chahiye', 'milega', 'mil', 'jayega', 'kya', 'aapke', 'paas', 'mujhe',
    'mera', 'mere', 'liye', 'hai', 'ho', 'dikhao', 'dikhaiye', 'batao', 'wala', 'wali',
    'mein', 'me', 'ka', 'ki', 'ke', 'ek', 'bhaiya', 'na', 'aur', 'haan', 'baat',
    'uh', 'hmm', 'has', 'be', 'from', 'by', 'brand', 'only', 'more', 'than', 'rupees', 'rs',
    'inr', 'bucks', 'approx', 'around', 'about', 'as', 'badhiya', 'sa',
    'bhai', 'yaar', 'dost', 'kripya', 'dekho', 'wale', 'achha', 'sahi', 'latest',
    'thoda', 'sasta', 'mehenga', 'waala'
}

STYLE_OR_MATERIAL_MODIFIERS = {
    'denim', 'leather', 'linen', 'cotton', 'silk', 'fleece', 'corduroy',
    'canvas', 'suede', 'satin', 'bomber', 'puffer', 'quilted', 'chikankari',
    'bifold', 'trifold', 'oversized', 'printed', 'graphic', 'pocket',
    'analog', 'digital', 'wireless', 'gaming', 'classic', 'court',
    'platform', 'tapered', 'cuffed', 'lightweight', 'training', 'slide',
    'flip', 'cushion', 'draped', 'halterneck', 'midi', 'mandarin',
    'poplin', 'oxford', 'baseball', 'trucker', 'velvet', 'wool', 'woolen',
    'nylon', 'polyester', 'mesh',
}


def clean_token(t: str) -> str:
    """Normalize a raw token."""
    t = t.lower()
    t = re.sub(r'^[^\w₹\-]+|[^\w\-]+$', '', t)
    return t


def parse_price_phrase(tokens: List[str], i: int) -> Optional[Tuple[int, int]]:
    """Try to parse a price starting at index i.
    Returns (price_value, end_index) or None.
    """
    n = len(tokens)
    if i >= n:
        return None

    # Hindi fractions
    if tokens[i] in ('saadhe', 'saade') and i + 2 < n:
        next_tok = tokens[i+1]
        digit = ENGLISH_NUMBERS.get(next_tok) or HINDI_NUMBERS.get(next_tok)
        if digit and tokens[i+2] in ('hazaar', 'hazar', 'thousand'):
            return (int((digit + 0.5) * 1000), i + 3)
        if digit and tokens[i+2] in ('sau', 'so', 'hundred'):
            return (int((digit + 0.5) * 100), i + 3)

    if tokens[i] in ('dhai', 'dhaiya') and i + 1 < n and tokens[i+1] in ('hazaar', 'hazar', 'thousand'):
        return (2500, i + 2)

    if tokens[i] == 'dedh' and i + 1 < n and tokens[i+1] in ('hazaar', 'hazar', 'thousand'):
        return (1500, i + 2)

    if tokens[i] in ('pandrah', 'pandra') and i + 1 < n and tokens[i+1] in ('sau', 'so', 'hundred'):
        return (1500, i + 2)
    if tokens[i] in ('satrah', 'satra') and i + 1 < n and tokens[i+1] in ('sau', 'so', 'hundred'):
        return (1700, i + 2)

    # Tens + Ones hundred
    if tokens[i] in ('twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'):
        tens = ENGLISH_NUMBERS[tokens[i]]
        if i + 2 < n and tokens[i+1] in ENGLISH_NUMBERS and tokens[i+2] in ('hundred', 'sau', 'so'):
            ones = ENGLISH_NUMBERS[tokens[i+1]]
            return ((tens + ones) * 100, i + 3)
        if i + 1 < n and tokens[i+1] in ('hundred', 'sau', 'so'):
            return (tens * 100, i + 2)

    # Teens hundred
    if tokens[i] in ('eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'):
        teens = ENGLISH_NUMBERS[tokens[i]]
        if i + 1 < n and tokens[i+1] in ('hundred', 'sau', 'so'):
            return (teens * 100, i + 2)

    # English fractions: "two and a half thousand" / "two and a half k" -> 2500
    if i + 4 < n and tokens[i] in ENGLISH_NUMBERS and tokens[i+1:i+4] == ['and', 'a', 'half'] and tokens[i+4] in ('thousand', 'hazaar', 'hazar', 'k'):
        return (int((ENGLISH_NUMBERS[tokens[i]] + 0.5) * 1000), i + 5)

    # Num thousand num hundred (supports digit strings e.g. "4 hazaar", "3.5 hazaar" or word numbers "four hazaar")
    num1: Optional[float] = ENGLISH_NUMBERS.get(tokens[i]) or HINDI_NUMBERS.get(tokens[i])
    if num1 is None:
        tok_num = tokens[i].replace(',', '')
        if re.fullmatch(r'\d+(?:\.\d+)?', tok_num) and float(tok_num) < 200:
            num1 = float(tok_num) if '.' in tok_num else int(tok_num)

    if num1 is not None and i + 1 < n and tokens[i+1] in ('thousand', 'hazaar', 'hazar'):
        val = int(num1 * 1000)
        if i + 3 < n and isinstance(num1, int):
            num2 = ENGLISH_NUMBERS.get(tokens[i+2]) or HINDI_NUMBERS.get(tokens[i+2])
            if num2 is None and tokens[i+2].isdigit() and int(tokens[i+2]) < 100:
                num2 = int(tokens[i+2])
            if num2 is not None and tokens[i+3] in ('hundred', 'sau', 'so'):
                return (val + num2 * 100, i + 4)
        return (val, i + 2)

    # Num hundred
    if num1 is not None and i + 1 < n and tokens[i+1] in ('hundred', 'sau', 'so'):
        return (int(num1 * 100), i + 2)

    # Digits and suffixes: '4k', '0.8k', '₹1500', '1,500', 'rs.2000', 'rs2000', 'inr1500'
    tok = tokens[i].replace(',', '')
    tok = re.sub(r'^(?:₹|rs\.?|inr)', '', tok)
    if tok.endswith('k'):
        try:
            val = float(tok[:-1]) * 1000
            return (int(val), i + 1)
        except ValueError:
            pass

    if tok.isdigit():
        val = int(tok)
        if val >= 200:
            return (val, i + 1)

    return None


WAIST_SIZES = {'28', '30', '32', '34', '36', '38'}
FOOTWEAR_CATEGORIES = {'running shoes', 'sneakers', 'sandals'}
FOOTWEAR_SIZES = {'6', '7', '8', '9', '10', '11'}
PRICE_BEFORE_GUARD = {
    'under', 'below', 'less', 'within', 'above', 'over', 'more', 'than',
    'max', 'min', 'minimum', 'budget', 'upto', 'around', 'about', 'approx',
    'starting', 'from', 'least',
}
PRICE_AFTER_SCALE = {'k', 'hundred', 'thousand', 'hazaar', 'hazar', 'sau', 'so', 'tak', 'rupees', 'rs', 'inr'}
MID_PHRASE_OPENERS = (
    {
        'in', 'by', 'from', 'under', 'below', 'within', 'above', 'over', 'up', 'to',
        'rs', 'rupees', 'inr', 'size', 'uk', 'waist', 'only', 'budget', 'max', 'min',
        'less', 'more', 'not', 'except', 'other', 'instead', 'no', 'make', 'change',
        'i', 'or', 'nor', 'and', 'starting', 'starts', 'between', 'around', 'approx',
        'about', 'upto', 'minimum', 'maximum', 'also', 'at', 'for', 'as', 'with',
    }
    | set(ENGLISH_NUMBERS.keys())
    | set(HINDI_NUMBERS.keys())
)


class IncrementalExtractor:
    """Maintains token sequence and incrementally extracts FilterState with safe fuzzy matching."""

    def __init__(self, catalogue_index=None):
        self.cat_idx = catalogue_index
        self.raw_words: List[str] = []
        self.tokens: List[str] = []
        self.token_raw_words: List[str] = []
        self.token_word_indices: List[int] = []
        self.consumed_indices: Set[int] = set()
        self.state = FilterState()
        self.last_correction_word: Optional[int] = None
        self.words_since_last_slot_change = 0
        self.stable_non_opener_words = 0
        self.last_token_consumed = False
        self.last_token_is_opener = False
        self._last_slot_snapshot: Optional[Tuple] = None
        self.boundary_cue_seen = False
        self.is_code_mixed = False
        self.correction_seen = False
        self.pending_number: Optional[Tuple[int, int]] = None

    def process_word(self, raw_word: str, word_index: int) -> FilterState:
        """Process one incoming word and return the updated FilterState."""
        self.raw_words.append(raw_word)
        prev_tok_count = len(self.tokens)
        token = clean_token(raw_word)
        if token:
            self.tokens.append(token)
            self.token_raw_words.append(raw_word)
            self.token_word_indices.append(word_index)

        if token in HINDI_NUMBERS or token in HINDI_COLOURS or token in ('chahiye', 'milega', 'dikhao', 'kya', 'hai'):
            self.is_code_mixed = True

        if token in CORRECTION_SIGNALS:
            self.correction_seen = True
            self.last_correction_word = word_index

        if raw_word.endswith((',', '.', '!', '?')):
            self.boundary_cue_seen = True

        self._extract_all_slots(word_index)

        tok_added = len(self.tokens) > prev_tok_count
        tok_idx = len(self.tokens) - 1 if tok_added else -1
        self.last_token_consumed = tok_added and (tok_idx in self.consumed_indices)
        self.last_token_is_opener = bool(token and token in MID_PHRASE_OPENERS)

        slot_snapshot = (
            self.state.get_signature(),
            tuple(
                (s, tuple(getattr(self.state, s).provenance))
                for s in ('category', 'colour', 'brand', 'size', 'max_price', 'min_price')
                if getattr(self.state, s) is not None
            ),
            tuple(sorted((k, tuple(sorted(v))) for k, v in self.state.excluded.items())),
        )
        if slot_snapshot != self._last_slot_snapshot or self.last_token_consumed:
            self.stable_non_opener_words = 0
            self._last_slot_snapshot = slot_snapshot
        elif token and not self.last_token_is_opener and not raw_word.endswith('.'):
            self.stable_non_opener_words += 1

        return self.state

    def _extract_all_slots(self, current_word_index: int) -> None:
        """Extract structured filters from the sequence of tokens seen so far,
        including negation awareness and homophone disambiguation.
        """
        tokens = self.tokens
        n = len(tokens)
        slots_found: Dict[str, Tuple[Any, int, List[str]]] = {}
        self.state.excluded.clear()
        self.consumed_indices.clear()

        def is_negated(start_i: int) -> bool:
            if start_i > 0 and tokens[start_i - 1] in NEGATION_WORDS:
                return True
            if start_i > 1 and (
                tokens[start_i - 2:start_i] == ['other', 'than']
                or tokens[start_i - 2:start_i] == ['instead', 'of']
                or (
                    tokens[start_i - 2] in ('not', 'except', 'without', 'excluding')
                    and tokens[start_i - 1] in ('in', 'by', 'from')
                )
            ):
                return True
            # Support conjunctions: "except black or red", "neither black nor red"
            if start_i > 1 and tokens[start_i - 1] in ('or', 'nor', 'and'):
                for lookback in range(2, 5):
                    if start_i - lookback >= 0:
                        prev = tokens[start_i - lookback]
                        if prev in NEGATION_WORDS or prev in ('other', 'instead'):
                            return True
                        if prev not in ('or', 'nor', 'and', 'either', 'neither') and prev not in COLOURS and prev not in BRANDS_LOWER:
                            break
            return False

        def register_slot(slot_name: str, val: Any, start_i: int, end_i: int, mark_consumed: bool = False):
            w_idx = self.token_word_indices[end_i - 1] if end_i - 1 < len(self.token_word_indices) else current_word_index
            prov = list(self.token_raw_words[start_i:end_i]) or [slot_name]
            if mark_consumed:
                for idx in range(start_i, end_i):
                    self.consumed_indices.add(idx)

            if is_negated(start_i):
                self.state.exclude_filter(slot_name, str(val))
                if slot_name in slots_found and str(slots_found[slot_name][0]).lower() == str(val).lower():
                    del slots_found[slot_name]
            else:
                if slot_name in self.state.excluded:
                    self.state.excluded[slot_name].discard(str(val).lower())
                    if not self.state.excluded[slot_name]:
                        del self.state.excluded[slot_name]
                slots_found[slot_name] = (val, w_idx, prov)

        i = 0
        while i < n:
            tok = tokens[i]

            # 1. Multi-word brand: 'kesar loom'
            matched_brand = None
            for phrase, brand_name in MULTI_WORD_BRANDS:
                plen = len(phrase)
                if tokens[i:i+plen] == phrase:
                    matched_brand = brand_name
                    register_slot('brand', matched_brand, i, i + plen, mark_consumed=True)
                    i += plen
                    break
            if matched_brand:
                continue

            # 2. Single-word brand (exact match)
            if tok in BRANDS_LOWER:
                register_slot('brand', BRANDS_LOWER[tok], i, i + 1, mark_consumed=True)
                i += 1
                continue

            # 3. Safe fuzzy match for brand (only if len >= FUZZY_MIN_LEN)
            if len(tok) >= FUZZY_MIN_LEN:
                matched_fuzzy_brand = None
                for b_low, b_orig in BRANDS_LOWER.items():
                    if len(b_low) >= FUZZY_MIN_LEN and levenshtein_1(tok, b_low):
                        matched_fuzzy_brand = b_orig
                        break
                if matched_fuzzy_brand:
                    register_slot('brand', matched_fuzzy_brand, i, i + 1, mark_consumed=True)
                    i += 1
                    continue

            # 4. Multi-word categories (with fuzzy token matching)
            matched_cat = None
            for phrase, cat_name in MULTI_WORD_CATEGORIES:
                plen = len(phrase)
                if i + plen <= n:
                    window = tokens[i:i+plen]
                    match = True
                    for p_word, w_word in zip(phrase, window):
                        if p_word != w_word:
                            if len(w_word) >= FUZZY_MIN_LEN and levenshtein_1(p_word, w_word):
                                continue
                            match = False
                            break
                    if match:
                        matched_cat = cat_name
                        cat_start = i + 1 if (plen >= 2 and phrase[0] in STYLE_OR_MATERIAL_MODIFIERS) else i
                        register_slot('category', matched_cat, cat_start, i + plen, mark_consumed=True)
                        i += plen
                        break
            if matched_cat:
                continue

            # 5. Single-word categories (exact + synonyms)
            if tok in SINGLE_WORD_CATEGORIES:
                register_slot('category', SINGLE_WORD_CATEGORIES[tok], i, i + 1, mark_consumed=True)
                i += 1
                continue

            # 6. Safe fuzzy match for categories (only if len >= FUZZY_MIN_LEN and not a material/style modifier)
            if len(tok) >= FUZZY_MIN_LEN and tok not in STYLE_OR_MATERIAL_MODIFIERS:
                matched_fuzzy_cat = None
                for c_syn, c_canon in SINGLE_WORD_CATEGORIES.items():
                    if len(c_syn) >= FUZZY_MIN_LEN and levenshtein_1(tok, c_syn):
                        matched_fuzzy_cat = c_canon
                        break
                if matched_fuzzy_cat:
                    register_slot('category', matched_fuzzy_cat, i, i + 1, mark_consumed=True)
                    i += 1
                    continue

            # 7. Compound colours
            matched_col = None
            for phrase, col_name in COMPOUND_COLOURS:
                plen = len(phrase)
                if tokens[i:i+plen] == phrase:
                    matched_col = col_name
                    register_slot('colour', matched_col, i, i + plen, mark_consumed=True)
                    i += plen
                    break
            if matched_col:
                continue

            # 8. Single-word colours (protect "black and white" from overwriting primary colour)
            is_conj_colour = (
                'colour' in slots_found
                and i >= 2
                and tokens[i - 1] == 'and'
                and (tokens[i - 2] in COLOURS or tokens[i - 2] in COLOUR_MAP)
                and not is_negated(i)
            )
            if tok in COLOURS:
                if not is_conj_colour:
                    register_slot('colour', tok, i, i + 1, mark_consumed=True)
                i += 1
                continue
            if tok in COLOUR_MAP:
                if not is_conj_colour:
                    register_slot('colour', COLOUR_MAP[tok], i, i + 1, mark_consumed=True)
                i += 1
                continue

            # 9. Price phrases
            p_res = parse_price_phrase(tokens, i)
            if p_res:
                val, end_idx = p_res

                # Check if preceding tokens specify min_price vs max_price
                is_min = False
                if i > 2 and tokens[i-3:i] in (['not', 'more', 'than'], ['no', 'more', 'than'], ['not', 'greater', 'than'], ['not', 'above', 'than']):
                    is_min = False
                elif i > 1 and tokens[i-2:i] in (['not', 'exceeding'], ['not', 'above'], ['not', 'over'], ['no', 'more'], ['less', 'than'], ['up', 'to']):
                    is_min = False
                elif i > 2 and tokens[i-3:i] in (['not', 'less', 'than'], ['no', 'less', 'than'], ['not', 'under', 'than']):
                    is_min = True
                elif i > 1 and tokens[i-2:i] in (['not', 'less'], ['not', 'under'], ['not', 'below'], ['no', 'less']):
                    is_min = True
                elif i > 1 and tokens[i-2:i] in (
                    ['more', 'than'], ['greater', 'than'], ['at', 'least'],
                    ['starting', 'from'], ['starting', 'at'], ['starts', 'at'], ['starts', 'from'],
                    ['minimum', 'of'], ['min', 'of'],
                    ['se', 'upar'], ['se', 'zyada'], ['se', 'jyada'], ['se', 'adhik']
                ):
                    is_min = True
                elif i > 0 and tokens[i-1] in ('above', 'over', 'min', 'minimum', 'exceeding', 'upar', 'zyada', 'jyada', 'adhik'):
                    is_min = True
                elif i > 0 and tokens[i-1] in ('from', 'starts', 'starting') and (i < 2 or tokens[i-2] not in ('under', 'below')):
                    is_min = True

                # Check succeeding post-position tokens (e.g. "3500 se upar", "7000 se kam")
                if end_idx < n:
                    if end_idx + 2 < n and tokens[end_idx:end_idx+3] in (['se', 'bhi', 'zyada'], ['se', 'bhi', 'upar']):
                        is_min = True
                    elif end_idx + 1 < n and tokens[end_idx:end_idx+2] in (
                        ['se', 'upar'], ['se', 'zyada'], ['se', 'jyada'], ['se', 'adhik'],
                        ['and', 'above'], ['or', 'above'], ['and', 'more'], ['or', 'more'], ['and', 'over'], ['or', 'over']
                    ):
                        is_min = True
                    elif tokens[end_idx] in ('plus', 'onwards', 'upar', 'zyada', 'jyada', 'adhik'):
                        is_min = True
                    elif end_idx + 1 < n and tokens[end_idx:end_idx+2] in (['se', 'kam'], ['se', 'niche']):
                        is_min = False
                    elif tokens[end_idx] in ('kam', 'niche', 'tak'):
                        is_min = False

                # Check for range syntax: "between 2000 and 5000" or "2000 to 5000"
                is_range_start = (i > 0 and tokens[i-1] == 'between')
                has_range_sep = (end_idx < n and tokens[end_idx] in ('and', 'to', '-'))

                if (is_range_start or has_range_sep) and end_idx < n:
                    sep_offset = 1 if has_range_sep else 0
                    p_res2 = parse_price_phrase(tokens, end_idx + sep_offset)
                    if p_res2:
                        val2, end_idx2 = p_res2
                        register_slot('min_price', min(val, val2), i, end_idx, mark_consumed=True)
                        register_slot('max_price', max(val, val2), end_idx + sep_offset, end_idx2, mark_consumed=True)
                        i = end_idx2
                        continue

                slot_name = 'min_price' if is_min else 'max_price'
                register_slot(slot_name, val, i, end_idx, mark_consumed=True)
                i = end_idx
                continue

            # 10. Size phrases
            if tokens[i:i+2] == ['extra', 'large']:
                register_slot('size', 'XL', i, i + 2, mark_consumed=True)
                i += 2
                continue
            if tokens[i:i+2] == ['extra', 'small']:
                register_slot('size', 'XS', i, i + 2, mark_consumed=True)
                i += 2
                continue
            if tokens[i:i+3] == ['double', 'extra', 'large']:
                register_slot('size', 'XXL', i, i + 3, mark_consumed=True)
                i += 3
                continue
            if tokens[i:i+2] == ['double', 'xl']:
                register_slot('size', 'XXL', i, i + 2, mark_consumed=True)
                i += 2
                continue
            if tok in ('small', 'medium', 'large', 'xs', 'xl', 'xxl', '2xl'):
                register_slot('size', SIZE_WORDS.get(tok, tok.upper()), i, i + 1, mark_consumed=True)
                i += 1
                continue

            if tok in ('size', 'uk', 'waist', 'number') and i + 1 < n:
                next_t = tokens[i+1]
                num = (
                    ENGLISH_NUMBERS.get(next_t)
                    or HINDI_NUMBERS.get(next_t)
                    or SIZE_HOMOPHONES.get(next_t)
                )
                if num is not None and str(num) in ALL_SIZES:
                    register_slot('size', str(num), i, i + 2, mark_consumed=True)
                    i += 2
                    continue
                elif next_t in ALL_SIZES:
                    register_slot('size', next_t.upper() if next_t.isalpha() else next_t, i, i + 2, mark_consumed=True)
                    i += 2
                    continue
                elif next_t.upper() in ALL_SIZES:
                    register_slot('size', next_t.upper(), i, i + 2, mark_consumed=True)
                    i += 2
                    continue

            if i + 1 < n and tokens[i+1] in ('uk', 'waist', 'size', 'number'):
                num = (
                    ENGLISH_NUMBERS.get(tok)
                    or HINDI_NUMBERS.get(tok)
                    or SIZE_HOMOPHONES.get(tok)
                )
                if num is not None and str(num) in ALL_SIZES:
                    register_slot('size', str(num), i, i + 2, mark_consumed=True)
                    i += 2
                    continue
                elif tok in ALL_SIZES:
                    register_slot('size', tok.upper() if tok.isalpha() else tok, i, i + 2, mark_consumed=True)
                    i += 2
                    continue

            if tok in ('actually', 'sorry', 'oops') and i + 1 < n:
                next_t = tokens[i+1]
                num = (
                    ENGLISH_NUMBERS.get(next_t)
                    or HINDI_NUMBERS.get(next_t)
                    or SIZE_HOMOPHONES.get(next_t)
                )
                if num is not None and str(num) in ALL_SIZES:
                    register_slot('size', str(num), i + 1, i + 2, mark_consumed=True)
                    i += 2
                    continue
                elif next_t in ALL_SIZES or next_t.upper() in ALL_SIZES:
                    register_slot('size', next_t.upper() if next_t.isalpha() else next_t, i + 1, i + 2, mark_consumed=True)
                    i += 2
                    continue

            # Bare waist sizes (28..38) or bare footwear sizes (6..11 when footwear category is known)
            prev_tok = tokens[i - 1] if i > 0 else ""
            next_tok = tokens[i + 1] if i + 1 < n else ""
            if prev_tok not in PRICE_BEFORE_GUARD and next_tok not in PRICE_AFTER_SCALE:
                if tok in WAIST_SIZES:
                    register_slot('size', tok, i, i + 1, mark_consumed=True)
                    i += 1
                    continue
                active_cat = slots_found.get('category', (None,))[0]
                if tok in FOOTWEAR_SIZES and active_cat in FOOTWEAR_CATEGORIES:
                    register_slot('size', tok, i, i + 1, mark_consumed=True)
                    i += 1
                    continue

            i += 1

        # 11. Catalogue Grounding (Mutual Inference):
        # A. If size is exclusively in ONE category (e.g. waist sizes in jeans), infer category:
        if 'size' in slots_found and 'category' not in slots_found:
            s_val = str(slots_found['size'][0])
            if s_val in SIZE_EXCLUSIVE_CATEGORY:
                slots_found['category'] = (
                    SIZE_EXCLUSIVE_CATEGORY[s_val],
                    slots_found['size'][1],
                    [f"inferred from {s_val}"],
                )

        # B. If brand makes exclusively ONE category, infer category if missing:
        if 'brand' in slots_found and 'category' not in slots_found:
            b_low = str(slots_found['brand'][0]).lower()
            if b_low in BRAND_EXCLUSIVE_CATEGORY:
                inferred_cat = BRAND_EXCLUSIVE_CATEGORY[b_low]
                slots_found['category'] = (
                    inferred_cat,
                    slots_found['brand'][1],
                    [f"inferred from {slots_found['brand'][0]}"],
                )

        # Resolve conflicting price bounds or price corrections (e.g. "under 400 sorry above 5000")
        if 'min_price' in slots_found and 'max_price' in slots_found:
            min_val, min_w, _ = slots_found['min_price']
            max_val, max_w, _ = slots_found['max_price']
            has_between_or_to = (
                ('between' in tokens and ('and' in tokens or 'to' in tokens))
                or any(
                    tokens[j] in ('to', '-') and j > 0 and j + 1 < n
                    and parse_price_phrase(tokens, j - 1) is not None
                    and parse_price_phrase(tokens, j + 1) is not None
                    for j in range(n)
                )
            )

            has_correction_between = False
            first_w, second_w = sorted([min_w, max_w])
            for t_idx in range(max(0, first_w - 1), min(len(tokens), second_w)):
                if tokens[t_idx] in CORRECTION_SIGNALS:
                    has_correction_between = True
                    break

            if not has_between_or_to and (min_val >= max_val or has_correction_between):
                # The later price token supersedes the earlier one
                if min_w > max_w:
                    del slots_found['max_price']
                else:
                    del slots_found['min_price']

        # Update FilterState
        for slot in ('category', 'colour', 'brand', 'size', 'max_price', 'min_price'):
            if slot in slots_found:
                val, w_idx, prov = slots_found[slot]
                current_fv = getattr(self.state, slot)
                if current_fv is None or current_fv.value != val:
                    self.state.set_filter(
                        slot=slot,
                        value=val,
                        confidence=0.98,
                        word_index=w_idx,
                        provenance=prov,
                        source_lang="hi" if self.is_code_mixed else "en"
                    )
                    self.words_since_last_slot_change = 0
                elif len(prov) > len(current_fv.provenance):
                    current_fv.provenance = prov
                    current_fv.word_index = w_idx
            else:
                setattr(self.state, slot, None)

        self.words_since_last_slot_change += 1

    def has_closure_cue(self) -> bool:
        """Check if recent tokens or structural signals indicate query completion."""
        tokens = self.tokens
        if not tokens:
            return False

        # 1. Universal politeness / closure words
        if tokens[-1] in UNIVERSAL_CLOSURE_WORDS or (len(tokens) >= 2 and tokens[-2] in UNIVERSAL_CLOSURE_WORDS):
            return True

        # 2. Structural closing phrases (e.g. 'for a', 'as a', 'this week', 'have it')
        for cp in CLOSURE_PHRASES:
            cplen = len(cp)
            if len(tokens) >= cplen and tokens[-cplen:] == cp:
                return True

        # 3. General purpose clause: 'for [a/the/my]? [noun]' or 'as [a/the/my]? [noun]'
        # e.g. 'for college', 'for diwali', 'as a present', 'for my sister'
        if len(tokens) >= 2:
            prep_idx = None
            if tokens[-2] in ('for', 'as'):
                prep_idx = -2
            elif len(tokens) >= 3 and tokens[-3] in ('for', 'as') and tokens[-2] in ('a', 'an', 'the', 'my'):
                prep_idx = -3

            if prep_idx is not None:
                last_tok = tokens[-1]
                if last_tok not in ('under', 'below', 'less', 'max', 'budget', 'above', 'over', 'within', 'upto'):
                    if last_tok not in SINGLE_WORD_CATEGORIES and last_tok not in COLOURS and last_tok not in ALL_SIZES:
                        return True

        return False

    def is_in_cooldown(self, current_word_index: int) -> bool:
        """Returns True if agent is within CORRECTION_COOLDOWN words of last correction."""
        if self.last_correction_word is None:
            return False
        return (current_word_index - self.last_correction_word) < CORRECTION_COOLDOWN

    def is_phrase_stable(self, min_non_opener_words: int = 1) -> bool:
        """True when recent words are non-opener, non-consumed trailing context."""
        if self.last_token_consumed or self.last_token_is_opener:
            return False
        if self.raw_words and self.raw_words[-1].endswith('.'):
            return False
        return self.stable_non_opener_words >= min_non_opener_words

    def get_residual_query(self) -> str:
        """Return non-filter, non-stopword tokens for descriptive search ranking."""
        tokens = self.tokens
        filter_tokens = set()
        for s in ('category', 'colour', 'brand', 'size', 'max_price', 'min_price'):
            fv = getattr(self.state, s)
            if fv is not None:
                val_str = str(fv.value).lower()
                filter_tokens.add(val_str)
                for part in val_str.split():
                    filter_tokens.add(part)

        price_operators = {
            'under', 'below', 'less', 'within', 'above', 'over', 'more', 'greater', 'than',
            'max', 'maximum', 'min', 'minimum', 'budget', 'upto', 'up', 'around', 'approx',
            'price', 'rupees', 'rs', 'inr', 'bucks', 'k', 'hazaar', 'hazar', 'thousand',
            'hundred', 'sau', 'so', 'cost', 'worth', 'starts', 'starting', 'exceeding',
            'onwards', 'plus', 'se', 'kam', 'tak', 'niche', 'upar', 'zyada', 'jyada', 'adhik'
        }

        size_indicators = {
            'size', 'uk', 'waist', 'number', 'no', 'inch', 'inches',
            'small', 'medium', 'large', 'xs', 'xl', 'xxl', '2xl', 'xxs',
            's', 'm', 'l'
        }

        category_keywords = set(CATEGORIES)
        category_keywords.update(SINGLE_WORD_CATEGORIES.keys())
        category_keywords.update(SINGLE_WORD_CATEGORIES.values())
        for phrase, _ in MULTI_WORD_CATEGORIES:
            category_keywords.update(phrase)

        brand_keywords = set(BRANDS_LOWER.keys())
        for phrase, _ in MULTI_WORD_BRANDS:
            brand_keywords.update(phrase)

        colour_keywords = set(COLOURS)
        colour_keywords.update(COLOUR_MAP.keys())
        for phrase, _ in COMPOUND_COLOURS:
            colour_keywords.update(phrase)

        res_tokens = []
        for idx, t in enumerate(tokens):
            if t in STYLE_OR_MATERIAL_MODIFIERS:
                if t not in res_tokens:
                    res_tokens.append(t)
                continue
            if idx in self.consumed_indices:
                continue
            if (
                t in STOPWORDS
                or t in UNIVERSAL_CLOSURE_WORDS
                or t in CORRECTION_SIGNALS
                or t in NEGATION_WORDS
                or t in price_operators
                or t in size_indicators
                or t in filter_tokens
                or t in category_keywords
                or t in brand_keywords
                or t in colour_keywords
                or t in ALL_SIZES
                or t.isdigit()
            ):
                continue
            if t not in res_tokens:
                res_tokens.append(t)

        self.state.residual_tokens = res_tokens
        return " ".join(res_tokens)

    def flush(self) -> FilterState:
        """Flush buffer and finalize state."""
        self._extract_all_slots(len(self.tokens))
        self.get_residual_query()
        return self.state
