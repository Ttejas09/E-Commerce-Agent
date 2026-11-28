"""Tunable parameters for the e-commerce search agent."""

# --- Confidence & Commit ---
COMMIT_THRESHOLD = 0.94          # min confidence to commit a filter value

# --- Search limits ---
MAX_SEARCHES = 4                 # max catalogue searches during streaming (+reserved final search)
FINISH_BUDGET = 8                # max cumulative searches including finish() relaxation

# --- Correction handling ---
CORRECTION_COOLDOWN = 4          # word-index gap before same-slot correction triggers cooldown

# --- Fuzzy matching ---
FUZZY_MIN_LEN = 5                # tokens shorter than this skip fuzzy matching

# --- Price ---
PRICE_AROUND_MARGIN = 0.15       # ±15 % band for relaxation and optional "around X" margin
