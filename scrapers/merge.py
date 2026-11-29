"""
Merges the 4 retailers' scraped JSON files into one data/products.json in the
shape the frontend expects, matching the same product across retailers by
fuzzy name similarity (there's no shared SKU/barcode across these 4 sites, so
exact matching isn't possible; this is a best-effort automated match, not a
guarantee every cluster is 100% the same product/size).

Also writes data/last_updated.json with the timestamp of this run, which the
site displays as "Prices last updated: ..." so visitors can see how fresh the
data is.

Run this after all 4 scrapers have produced their per-retailer JSON files.

Price history (2026-10-05): also reads/writes data/price_history.json, a
running weekly log of each product's lowest in-stock price, keyed by product
NAME (the same stable key favourites already use -- the numeric `id` field
gets reassigned every run, so it can't be used as a key across weeks). Each
product row written to products.json gets a few extra derived fields
(price_trend, price_last_seen, price_weeks_tracked, price_is_lowest_ever) so
index.html can show a "down from last week" / "lowest price yet" badge
without fetching or cross-referencing a second file. See
update_price_history() below for the full logic.

Price per litre (2026-10-05): each row also gets a `volume_litres` field
(see build_product_row below), so index.html can show price-per-litre next
to price-per-bottle for comparing different bottle/can/pack sizes of what's
otherwise the same drink. Reuses the existing extract_size_ml/
extract_pack_count parser this file already runs for cluster-matching,
rather than a second copy of that logic; null when the name states no size
at all.

Matching fix (2026-09-15): the old matching only compared full normalized
names character-by-character (difflib's SequenceMatcher ratio). That let two
completely different products get merged into one row whenever the SURROUNDING
words happened to line up closely even if the actual brand name didn't: BMMI's
"Red Rose Extra Strong Beer 12% Can 50cl [24 Pack]" and GBI Express's
"Red Horse Extra Strong 33cl Cans x24" scored as a "match" because both share
"Red", "Extra Strong" and "Can(s)", even though "Rose" and "Horse" are
different brands entirely. Fixed by also requiring the two names' SIGNIFICANT
words (ignoring generic filler words like "extra", "strong", "can", "beer",
"pack") to actually overlap by more than half; "Red Rose" vs "Red Horse" now
correctly fails this check (their only shared significant word is "red") even
though the old character-based score still looks close. This is a stricter
rule than before, so a few genuinely-matching products that used to cluster
might now show up as separate rows instead; that's the safer trade-off, since
a wrong price merged into the wrong product is worse than two rows that could
have been one.

File-corruption fix (2026-09-15): this whole file had been accidentally
overwritten with a copy of _common.py's content (pasted into the wrong file
on GitHub), some hours after the matching fix above was first written. Since
_common.py only defines helper functions and never calls a main() of its
own, running "python scrapers/merge.py" silently did nothing at all: no
error, no output, and critically no updated products.json or
last_updated.json, even though all 4 scrapers kept refreshing their own
per-retailer files every day. That's why "Prices last updated" stopped
advancing and the live comparison table stayed frozen on old data (including
old cross-retailer mismatches and stale prices) despite the daily scrape
still technically "succeeding". Restored from the last good commit.

Out-of-stock passthrough fix (2026-09-15): even before the corruption above,
this file only ever copied a retailer's price_bhd into the merged row and
threw away its in_stock flag entirely. Each scraper already works out
per-retailer whether an item is genuinely out of stock (BMMI, A&E, GBI
Express, NHSC each have their own out-of-stock detection, see their own
docstrings), but that information never reached products.json, so the
frontend had no way to know a listed price was stale/unavailable and showed
it as a normal, purchasable price regardless. Fixed by also carrying a
"{retailer}_in_stock" flag through into each merged row, so the frontend can
show "Out of Stock" for that one retailer instead of a live-looking price,
and can leave an out-of-stock price out of the "lowest price" comparison
(see the matching index.html fix).

Size-blind matching fix (2026-09-15): normalize() strips out size tokens
("75cl", "1L", "4-pack", ...) before comparing two names, on the theory that
one site might write "Famous Grouse 75cl" and another "Famous Grouse Scotch
Whisky" without a size at all, and those should still count as a match. But
stripping the size ALSO means two names that both DO carry a size, and
whose sizes actually differ, could still be treated as a match purely on
the strength of the rest of the name -- confirmed live: "The Famous Grouse
Scotch Whisky 75cl" (A&E, BD 14.200), "The Famous Grouse Scotch Whisky 1L"
(GBI Express, BD 12.000) and "FAMOUS GROUSE SCOTCH WHISKY 1LTR" (NHSC, BD
16.500) were all merged into one row and displayed under the 75cl product's
name, even though the GBI and NHSC listings are actually 1 litre bottles,
not 75cl -- a completely different, larger size at a different price. Fixed
by parsing each name's own size separately (extract_size_ml, recognising
cl/ml/l/ltr/litre) and refusing to merge two items whose sizes are BOTH
known and clearly different (see sizes_conflict); when a size can't be read
from one or both names, the existing name-similarity check still decides,
same as before.

Swapped-word fix (2026-09-15): confirmed live that "Johnnie Walker Black
Label 75cl" (BMMI, BD 48.725; GBI Express, BD 61.000) had picked up NHSC's
"JOHNNIE WALKER BLUE LABEL 75CL" (BD 236.500) into the same row -- Black
Label and Blue Label are two completely different whiskies (roughly 5x the
price apart), not the same product. The word-overlap check above only asks
whether MOST of the significant words match (more than half), and "black"
vs "blue" is just one word out of four ("johnnie", "walker", "___", "label"),
so it scored 60% overlap and passed, the same way "Red Rose" vs "Red Horse"
used to before the matching fix higher up in this file. Rather than special-
casing "black"/"blue" (or "red"/"rose"/"horse", or the next pair someone
finds), this is fixed generally: whenever BOTH names have at least one
significant word the other one doesn't (a word was swapped for a different
word, not just added or dropped), they're now never treated as a match, no
matter how high the overlap score is otherwise (see words_conflict). A name
that's simply a fuller/shorter version of the other (e.g. "Famous Grouse"
vs "Famous Grouse Scotch Whisky", where every word on the short side also
appears on the long side) is unaffected by this and still governed by the
existing overlap-ratio check, since nothing was swapped there, only added.

Pack-count fix (2026-09-15): confirmed live that BMMI's "Smirnoff Ice 27.5cl
[24 Pack]" (BD 48.725) had picked up African & Eastern's "Smirnoff Ice
[6-Pack]" (BD 16.137) into the same row -- a box of 24 and a box of 6 are
not the same purchase, never mind the same price. This happened because
the size check only ever looked at the size of ONE bottle/can (both are
27.5cl Smirnoff Ice cans), and had no idea how many of them came in the
box, so a 6-pack and a 24-pack of literally the same can looked identical
to it. Fixed the same way as the bottle-size fix: extract_pack_count()
reads the pack size straight out of the name (covers every phrasing seen
across all 4 sites' real listings: "24 Pack", "6-Pack", "Case of 24", "24 X
33CL", "Cans X24"), and two listings are never merged when their pack
counts disagree. Unlike bottle size, a listing that doesn't mention a pack
count at all is treated as a single bottle/can (pack count 1), since that's
what "no pack wording" means on every site checked here, so a plain
single-bottle listing on one site still matches a plain single-bottle
listing on another.

Terse-vs-descriptive name fix (2026-09-16): confirmed live that BMMI's
"Famous Grouse 75cl" was NOT being merged with the row that GBI's "The
Famous Grouse Scotch Whisky 75cl" and A&E's own listing had already
formed, even though every one of these is the same 75cl bottle --
reported directly, with these exact two names, as one of the app's open
issues. Root cause: the word-overlap check only counted a word as
"generic" (ignorable) if it was a wrapping/packaging word like "can" or
"pack" -- it had no idea that "scotch", "whisky", "whiskey", "scotland"
and "blended" are just as generic across whisky listings on these sites,
so BMMI's terse "Famous Grouse" (2 significant words) was being compared
against GBI's fuller "Famous Grouse Scotch Whisky" (4 significant words)
as if "scotch" and "whisky" were brand-identifying facts. Fixed by adding
those five words to GENERIC_WORDS, so both names reduce to the exact same
significant-word set, {"famous", "grouse"}.

Age-phrasing fix (2026-09-16): the same investigation found "Chivas Regal
18 Year Old Blended Whisky 75cl" (one retailer's phrasing) failing to
match "Chivas Regal Scotch Whisky Scotland 18 YO Blended 75cl" (another
retailer's phrasing for the exact same 18-year-old bottle) -- "18 Year
Old" tokenizes into three separate words ("18", "year", "old") while "18
YO" tokenizes into two ("18", "yo"), so "year"/"old" on one side and "yo"
on the other looked like a swapped/conflicting fact even though they mean
the same age statement. Fixed by canonicalising every age phrasing found
in a name -- "18 Year(s) Old", "18 YO", "18 Yrs", "18 Y.O." and
already-fused "18YO" -- into one consistent "18yo" token before any other
comparison runs, so different sites' phrasing of the same age reduces to
the same significant word instead of looking like a factual difference.

Exact-match-only rewrite (2026-09-16): fixing the two cases above by
loosening word_overlap()'s old ">50% of the words in common" threshold
opened a worse hole, caught by testing rather than a user report: a bare
"Chivas Regal 75cl" (no age, no edition stated) started matching BOTH
"Chivas Regal Scotch Whisky Scotland 12YO Blended 75cl" (a specific age)
AND completely unrelated "Chivas Regal Ultis Scotch Whisky" (a distinct,
much pricier limited-edition bottling) -- in both cases the fuller name's
one extra significant word ("12yo" / "ultis") wasn't enough, on its own,
to fail a >50%-overlap check, even though it's exactly the kind of fact
that makes them different products. Whatever that extra word turns out to
be next time isn't something a fixed word list can anticipate. So rather
than special-casing it (an age-presence guard alone would have caught the
12YO case but not "Ultis"), the matching rule is now simply: two names
must reduce to the EXACT SAME set of significant words to be considered
the same product at all -- no partial-overlap fraction, no "one name is
just a shorter version of the other" allowance. This is provably safe
against every failure mode above: words_conflict() (a plain factual
swap, like Black Label vs Blue Label) already blocks the case where each
side has something the other lacks; the only gap was the OTHER case, one
side's words being a subset of the other's with something extra left
over, and requiring exact equality closes that gap directly. It doesn't
lose either real fix above -- "Famous Grouse" (both sides reduce to
identical sets once "scotch"/"whisky" are generic) and "18 Year Old" vs
"18 YO" (both reduce to identical sets once the age is canonicalised)
both still match exactly, since they always were equal sets, never
merely overlapping ones.

Asymmetric pack-wording fix (2026-09-19): confirmed live that BMMI's
"Guinness Draught 44cl [24 Pack]" and African & Eastern's "Guinness Draught
44cl [Case of 24]" -- the exact same product, a 24-can case of the same
44cl Guinness Draught -- were showing up as two separate rows instead of
one merged row. Root cause: normalize() only ever stripped the pack-count
wording out of the name when it was phrased as "N Pack"/"N-Pack" (that's
the only pack phrasing SIZE_RE's `\\d+[- ]pack` branch recognises), so "24
Pack" normalized down to just "guinness draught" (the "24" leaves WITH
"pack"), but "Case of 24" has no "pack" word next to its digit, so SIZE_RE
left the "24" sitting in the name untouched, normalizing to "guinness
draught case of 24" ("case"/"of" are already GENERIC_WORDS, but "24" isn't,
so it survives into significant_words). That asymmetry meant one side's
significant-word set was {"guinness", "draught", "24"} and the other's was
just {"guinness", "draught"} -- not equal sets, so words_conflict() (see
the "Exact-match-only rewrite" above) correctly refused to merge them, even
though extract_pack_count() already agreed both listings are a 24-pack.
Fixed by also running PACK_TOKEN_RE (the same regex extract_pack_count()
itself uses, so every phrasing it recognises -- "N Pack", "Case of N", "N
X", "X N" -- is covered here too) over the name during normalize(), so the
pack-count wording and its digit are stripped from the name consistently
regardless of which of the 4 sites' phrasings was used, the same way the
age and size tokens already are above. The pack count itself is still
compared exactly via extract_pack_count() on the ORIGINAL, unstripped name
(see cluster()'s separate pack_count check) -- this fix only changes what
counts as a "significant word" for the name-similarity check, not whether
two different pack counts can still match (they still can't).
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
import unicodedata
from urllib.parse import urlsplit, unquote, parse_qs

try:
    # Same folder as this file, so "python scrapers/merge.py" finds it. Used
    # to re-categorise every merged product from its name on each run (see
    # "Re-categorise on merge" note above), so a keyword fix in _common.py
    # shows up on the very next merge without waiting for a full re-scrape.
    from _common import guess_category_strict
except Exception:  # pragma: no cover - merge still works without it
    guess_category_strict = None

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RETAILER_FILES = {
    "bmmi": "bmmi.json",
    "ae": "ae.json",
    "gbi": "gbi.json",
    "nhsc": "nhsc.json",
}
RETAILER_LABELS = {"bmmi": "BMMI", "ae": "African & Eastern", "gbi": "GBI Express", "nhsc": "NHSC"}

HISTORY_PATH = DATA_DIR / "price_history.json"
# Keep roughly 6 months of weekly snapshots per product before trimming the
# oldest ones off, enough to show a meaningful trend without letting this
# file grow forever as the weekly scrape keeps running indefinitely.
HISTORY_MAX_ENTRIES = 26

SIZE_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:cl|ml|ltr|litre|liter|l)s?\b|\b\d+[- ]pack\b", re.IGNORECASE)
NOISE_RE = re.compile(r"\b(non[- ]vintage|vintage|bottle|original)\b|\bn\s*/\s*v\b", re.IGNORECASE)

# Same-thing-different-words fix (2026-10-10): the four shops describe the
# same bottle in different words, and the exact-word matching (see "Exact-
# match-only rewrite" above) treated every such difference as a different
# product. Each entry here rewrites one phrasing into the other BEFORE
# names are compared. Only industry-standard abbreviations and fixed label
# phrases are listed, never anything that tells two bottlings apart:
# "Very Special" IS "VS" on every cognac label; "Old No. 7" is the name of
# the standard Jack Daniel's, which other shops just call "Jack Daniel's".
SYNONYMS = [
    (re.compile(r"\bvery\s+special\s+old\s+pale\b", re.IGNORECASE), "vsop"),
    (re.compile(r"\bv\.?\s?s\.?\s?o\.?\s?p\.?(?=\s|$)", re.IGNORECASE), "vsop"),
    (re.compile(r"\bvery\s+special\b", re.IGNORECASE), "vs"),
    (re.compile(r"\bv\.\s?s\.?(?=\s|$)", re.IGNORECASE), "vs"),
    (re.compile(r"\bextra\s+old\b", re.IGNORECASE), "xo"),
    (re.compile(r"\bx\.\s?o\.?(?=\s|$)", re.IGNORECASE), "xo"),
    (re.compile(r"\bold\s+no\.?\s*7\b", re.IGNORECASE), ""),
    # "Single Malt" (2026-11-08): A&E writes "Glenfiddich 12 Year Old Single
    # Malt Scotch Whisky 70cl", BMMI and GBI just "Glenfiddich 12 YO 70cl", so
    # the A&E bottle sat on its own card. "malt" is already generic; folding
    # the phrase "single malt" into "malt" makes "single" drop out too, while
    # a bare "Single" elsewhere (Jack Daniel's Single Barrel) stays significant.
    (re.compile(r"\bsingle[\s-]+malt\b", re.IGNORECASE), "malt"),
]
PUNCT_RE = re.compile(r"[^a-z0-9 ]+")

# Recognises every age phrasing seen across these 4 sites -- "18 Year Old",
# "18 Years Old", "18 Yrs", "18 YO", "18 Y.O.", already-fused "18YO" -- and
# canonicalises whichever one appears into a single "18yo"-style token, so
# two sites describing the same age don't look like they disagree just
# because they phrased it differently (see "Age-phrasing fix" above).
AGE_RE = re.compile(r"\b(\d{1,2})\s*(?:years?|yrs?|y\.?o\.?)(?:\s*old)?\b", re.IGNORECASE)

# Recognises a bottle/can size written into the product name itself, in any
# of the unit spellings the 4 sites use between them (cl, ml, l, ltr, litre,
# liter), so it can be compared separately from the rest of the name -- see
# the "Size-blind matching fix" note above.
SIZE_TOKEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(cl|ml|ltr|litre|liter|l)s?\b", re.IGNORECASE)
UNIT_TO_ML = {"cl": 10, "ml": 1, "l": 1000, "ltr": 1000, "litre": 1000, "liter": 1000}

# Two known sizes are treated as genuinely different bottles once they're
# more than this fraction apart, which allows for small rounding differences
# in how a site prints the same nominal size (e.g. "750ml" vs "0.75L") without
# letting an actually-different size (750ml vs 1000ml, a 33% difference)
# through as a "match".
SIZE_TOLERANCE = 0.05

# Recognises how many bottles/cans a listing is FOR, in every phrasing seen
# across the 4 sites' real product names: "24 Pack", "6-Pack", "4pack",
# "Case of 24", "24 X 33CL", "Cans X24". Capped at 3 digits (1-999) so it
# never mistakes a 4-digit vintage year ("...Reserve X 2019") for a pack
# count. See the "Pack-count fix" note above.
PACK_TOKEN_RE = re.compile(
    r"\b(\d{1,3})\s*-?\s*pack\b"
    r"|\bcase\s+of\s+(\d{1,3})\b"
    r"|\b(\d{1,3})\s*x\b"
    r"|\bx\s*(\d{1,3})\b",
    re.IGNORECASE,
)

# Generic words that show up across many different brands/products and so
# don't help tell two DIFFERENT products apart (e.g. both "Red Rose" and
# "Red Horse" are "Extra Strong" beers sold in "Cans"). Excluded when checking
# whether two names' significant words actually overlap.
GENERIC_WORDS = {
    "extra", "strong", "beer", "beers", "can", "cans", "bottle", "bottles",
    "pack", "packs", "case", "cases", "x", "of", "the", "and", "a", "in",
    # Category-generic descriptor words added by the "Terse-vs-descriptive
    # name fix" -- these just restate the category (every whisky is
    # "scotch"/"whisky"/"whiskey", most Chivas-style blends say "blended",
    # "scotland" just names the country), so they don't help tell two
    # DIFFERENT products apart and were penalising a terse name (e.g. "Famous
    # Grouse 75cl") against a fuller one (e.g. "The Famous Grouse Scotch
    # Whisky 75cl") for no real reason.
    "scotch", "whisky", "whiskey", "scotland", "blended", "irish",
    # Category nouns and packaging words added 2026-10-10 (see "Naming
    # variation fix" above): one site says "Bacardi Superior Rum 75cl",
    # another just "Bacardi Superior 75cl"; one says "1 Litre Bottle",
    # another "1L". These words restate the category or the packaging,
    # they never tell two different products apart -- the size and pack
    # count are still compared separately and exactly.
    "gin", "vodka", "rum", "tequila", "liqueur", "liquer", "brandy", "litre",
    "liter", "ltr", "refillable",
    # Descriptor words added by the "Same-thing-different-words fix": where
    # the drink is from or what kind it is, which one shop prints and
    # another leaves out ("Jack Daniel's Tennessee Whiskey" vs "JACK
    # DANIELS", "Ardbeg 10 Year Old Malt Whisky" vs "ARDBEG 10 YEARS OLD",
    # "Absolut Vodka Sweden" vs "Absolut Vodka", "Absolut Blue Label" vs
    # "ABSOLUT VODKA BLUE"). None of these ever separate two variants of the
    # same brand; the words that do (Honey, Fire, Black, Blue, Single,
    # Reserve, ages, ...) stay significant.
    "tennessee", "kentucky", "straight", "malt", "label", "sweden", "cognac",
    "aromatic",
    # Added 2026-11-08 ("More cross-shop matches" fix): one shop prints
    # "Chateau Gassier Le Pas Du Moine", another "Gassier Le Pas Du Moine";
    # "Monkey Shoulder Triple Malt Blend" vs "...Triple Malt"; a wine's
    # "AOC" appellation tag. None of these ever tells two bottles apart.
    "chateau", "blend", "aoc",
    # Country of origin, which one shop adds and another leaves out
    # ("Jameson Irish Whiskey Ireland 1L" vs "JAMESON WHISKY 1 LTR"). Sweden
    # and Scotland were already here; a country never separates two bottles
    # of the same brand.
    "ireland", "france", "italy", "spain", "mexico", "japan", "japanese",
    "usa", "england", "holland", "netherlands", "germany", "australia",
    "russia", "poland", "india",
}

# A 4-digit vintage year (1950-2039) printed by one shop but left off by the
# other ("Chateau Du Tertre Margaux 75cl" vs "...Margaux 2018 75cl") is the
# same wine: Bahrain shops only stock the current vintage. Two DIFFERENT
# years on the two sides still keep them apart.
YEAR_RE = re.compile(r"^(19[5-9]\d|20[0-3]\d)$")

def clean_text(name):
    """Undoes the encoding junk some sites leave in names (a non-breaking
    space showing up as "Â\xa0", e.g. "Bud Light BottleÂ\xa030clÂ\xa0[24
    Pack]") and folds accents off ("Château" -> "Chateau", "Añejo" ->
    "Anejo"), so two sites spelling the same name with and without accents
    compare as equal. See "Naming variation fix" above."""
    n = name.replace("Â\xa0", " ").replace("\xa0", " ").replace("Â", "")
    n = unicodedata.normalize("NFD", n)
    return "".join(ch for ch in n if not unicodedata.combining(ch))


def normalize(name):
    n = clean_text(name).lower()
    # "Gordon's" and "Gordons" (and "Jack Daniel's" / "Jack Daniels") are
    # the same word -- drop the apostrophe rather than turning it into a
    # space, which used to split off a stray "s" word on one side only.
    n = re.sub(r"['\u2019`]", "", n)
    for pattern, replacement in SYNONYMS:
        n = pattern.sub(replacement, n)
    n = AGE_RE.sub(lambda m: m.group(1) + "yo", n)
    n = SIZE_RE.sub("", n)
    # Strip pack-count wording (every phrasing extract_pack_count() itself
    # recognises: "N Pack", "Case of N", "N X", "X N") before comparing
    # names, the same way size and age tokens are stripped above -- see the
    # "Asymmetric pack-wording fix" note in this file's docstring for why
    # leaving this out let "24 Pack" and "Case of 24" normalize to different
    # significant-word sets for the exact same product.
    n = PACK_TOKEN_RE.sub("", n)
    n = NOISE_RE.sub("", n)
    n = PUNCT_RE.sub(" ", n)
    n = re.sub(r"\s+", " ", n).strip()
    return n


# Nickname list (2026-11-09): the same standard bottle sold under two names
# at two shops ("Absolut Blue Label" at BMMI is "Absolut Vodka Original" at
# A&E and GBI; "Tanqueray 10" is "Tanqueray No. TEN"). Each entry only fires
# when ALL of its brand words are in the name, then drops (and optionally
# adds) words, so the two names end up with the same significant words.
# Only label names that mean the SAME bottle are listed; flavours and
# special editions (Black Ruby, Double Black, Gold, Supreme, ...) keep
# their own words and stay separate products.
# Format: (words that must all be present, words to drop, words to add)
NICKNAMES = [
    ({"absolut"}, {"blue", "original"}, set()),               # Absolut Blue Label = Absolut Original
    ({"smirnoff", "red"}, {"no", "21"}, set()),               # Smirnoff Red = Smirnoff No. 21 Red
    ({"smirnoff", "blue"}, {"no", "57", "100", "proof"}, set()),  # Smirnoff Blue = No. 57 = 100 proof
    ({"bacardi", "carta", "blanca"}, {"carta", "blanca", "white"}, {"superior"}),  # Carta Blanca = Superior
    ({"bacardi", "superior"}, {"white"}, set()),
    ({"johnnie", "walker", "black"}, {"12yo"}, set()),        # JW Black Label is the 12 year old
    ({"jim", "beam"}, {"white"}, set()),                      # Jim Beam White Label = standard Jim Beam
    ({"jameson", "triple", "distilled"}, {"triple", "distilled"}, set()),  # standard Jameson
    ({"jack", "daniel"}, {"daniel"}, {"daniels"}),            # "Jack Daniel" typo for Jack Daniel's
    ({"monkey", "shoulder"}, {"original", "triple"}, set()),  # the Original is the Triple Malt
    ({"glenfiddich", "15yo"}, {"solera", "vat", "03", "3"}, set()),  # 15 Solera, now called VAT 03
    ({"bulleit", "rye"}, {"95"}, set()),                      # Bulleit Rye = Bulleit 95 Rye
    ({"royal", "salute", "21yo"}, {"signature"}, set()),      # Royal Salute 21 Signature Blend
    ({"malibu"}, {"with", "coconut"}, set()),                 # Malibu White Rum (with Coconut)
    ({"jacobs", "creek"}, {"south", "australia", "adelaide", "hills"}, set()),  # region words
    ({"dab", "diat"}, {"pils"}, set()),                       # DAB Diat Pils
    ({"captain", "morgan", "spiced"}, {"gold"}, set()),       # Original Spiced (Gold)
    ({"tanqueray", "ten"}, {"ten", "no"}, {"10"}),            # Tanqueray No. TEN = Tanqueray 10
    ({"cuervo", "tradicional", "plata"}, {"plata"}, {"silver"}),  # Plata = Silver
]


def significant_words(norm_name):
    words = {w for w in norm_name.split() if w not in GENERIC_WORDS}
    for needed, drop, add in NICKNAMES:
        if needed <= words:
            words = (words - drop) | add
    return words


def word_overlap(words_a, words_b):
    """Jaccard similarity between two sets of significant words -- kept only
    for anything that still wants a similarity score to look at (e.g. ad hoc
    debugging); cluster() itself no longer uses this as a threshold check,
    see the "Exact-match-only rewrite" note above. 1.0 if both are empty
    (nothing to disagree on); 0.0 if one is empty and the other isn't."""
    if not words_a and not words_b:
        return 1.0
    union = words_a | words_b
    if not union:
        return 1.0
    return len(words_a & words_b) / len(union)


def extract_size_ml(name):
    """Best-effort bottle/can size in millilitres, read straight from the
    product name (e.g. "75cl" -> 750.0, "1L" -> 1000.0, "1LTR" -> 1000.0).
    Returns None when no size is found in the name at all, meaning "unknown"
    rather than "zero" -- callers must treat unknown as "can't compare", not
    as a mismatch."""
    m = SIZE_TOKEN_RE.search(clean_text(name))
    if not m:
        return None
    value, unit = m.groups()
    try:
        return float(value) * UNIT_TO_ML[unit.lower()]
    except (TypeError, ValueError, KeyError):
        return None


def sizes_conflict(size_a, size_b):
    """True only when BOTH items have a known size and those sizes are
    clearly different bottles (see SIZE_TOLERANCE). When either size is
    unknown, this returns False (not a conflict) and the existing
    name-similarity/word-overlap checks are left to decide, same as before
    this fix."""
    if size_a is None or size_b is None:
        return False
    if size_a <= 0 or size_b <= 0:
        return False
    return abs(size_a - size_b) / max(size_a, size_b) > SIZE_TOLERANCE


def extract_pack_count(name):
    """How many bottles/cans this listing is for (e.g. "24 Pack" -> 24,
    "Case of 6" -> 6, "24 X 33CL" -> 24). Unlike extract_size_ml, a missing
    pack indicator defaults to 1 rather than "unknown" -- almost every
    single-bottle listing across these 4 sites simply doesn't mention a
    pack count at all, so treating that silence as "this is one bottle" is
    the safe, common-case reading, and it's what lets a single-bottle
    listing on one site still match a single-bottle listing on another that
    also says nothing about pack size."""
    m = PACK_TOKEN_RE.search(clean_text(name))
    if not m:
        return 1
    for group in m.groups():
        if group is not None:
            try:
                return int(group)
            except (TypeError, ValueError):
                return 1
    return 1


# Whisky type clash (2026-11-29): "blended", "single malt" and "malt" are
# GENERIC_WORDS (one shop prints them, another leaves them out), so a
# blend and a single malt of the same brand could reduce to the same
# words: GBI's "Akashi Blended Japanese Whisky 50cl" (20.000) was merged
# with BMMI's "Akashi Japanese Single Malt Whisky 50cl" (52.900). When ONE
# name says blended and the OTHER says single malt (or pure/blended malt
# vs grain), they are never the same bottle.
_BLEND_RE = re.compile(r"\bblend(?:ed)?\b", re.IGNORECASE)
_SINGLE_MALT_RE = re.compile(r"\bsingle\s+malt\b", re.IGNORECASE)


def whisky_type_conflict(name_a, name_b):
    a_blend, b_blend = bool(_BLEND_RE.search(name_a)), bool(_BLEND_RE.search(name_b))
    a_sm, b_sm = bool(_SINGLE_MALT_RE.search(name_a)), bool(_SINGLE_MALT_RE.search(name_b))
    return (a_blend and b_sm and not a_sm) or (b_blend and a_sm and not b_sm)


def words_conflict(sig_words_a, sig_words_b):
    """True when the two names' significant-word sets aren't identical --
    either a word was swapped for a different one ("Johnnie Walker Black
    Label" vs "...Blue Label"), or one side simply has an extra word the
    other lacks ("Chivas Regal 75cl" vs "Chivas Regal Scotch Whisky
    Scotland 12YO Blended 75cl", once the generic "scotch"/"whisky"/etc.
    words are stripped from both, still differ by "12yo"). See the
    "Exact-match-only rewrite" note above for why this now requires exact
    equality rather than a partial-overlap fraction: a name that's purely a
    generic-word-padded version of the other (e.g. "Famous Grouse" vs "The
    Famous Grouse Scotch Whisky", once "the"/"scotch"/"whisky" are stripped
    as generic) reduces to the SAME set on both sides, so it still passes
    here same as before -- only a genuine one-sided extra WORD (not just
    extra filler) now blocks the match."""
    if sig_words_a == sig_words_b:
        return False
    years_a = {w for w in sig_words_a if YEAR_RE.match(w)}
    years_b = {w for w in sig_words_b if YEAR_RE.match(w)}
    if years_a and years_b:
        return True
    rest_a, rest_b = sig_words_a - years_a, sig_words_b - years_b
    if rest_a == rest_b:
        return False
    # Typo tolerance: exactly one word differs on each side, both are long
    # (6+ letters) and they're one letter apart ("Hendricks's" vs
    # "Hendricks"). Short words and real swaps ("Black"/"Blue",
    # "Honey"/"Fire") are far more than one letter apart, so they still
    # block the match.
    only_a, only_b = rest_a - rest_b, rest_b - rest_a
    if len(only_a) == 1 and len(only_b) == 1:
        wa, wb = next(iter(only_a)), next(iter(only_b))
        if min(len(wa), len(wb)) >= 6 and not wa.isdigit() and not wb.isdigit() and _one_edit_apart(wa, wb):
            return False
    return True


def _one_edit_apart(a, b):
    """True when a and b differ by exactly one inserted, deleted or changed
    letter."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1; j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) == len(b):
            i += 1
        j += 1
    return edits + (len(b) - j) + (len(a) - i) <= 1


# Unknown-size price guard (2026-10-10): when a listing's name gives no
# bottle size, sizes_conflict() can't tell a 75cl from a 1L, so two such
# listings used to merge on name alone ("Bombay Sapphire Gin" at 35.420 with
# "Bombay Sapphire Gin 75cl" at 20.025; "Belvedere Pure Vodka" at 77.760
# with the 75cl at 39.600). Only in that unknown-size case, a price gap of
# more than UNKNOWN_SIZE_MAX_RATIO now blocks the merge, and so does a
# miniature or magnum on the other side (see the function). Listings that DO
# both state a size are never held back by price -- a big gap there can be a
# genuine deal (GBI's online prices run 20% under its shelf price).
UNKNOWN_SIZE_MAX_RATIO = 1.5


def unknown_size_price_mismatch(item_a, item_b):
    if item_a.get("_size_ml") is not None and item_b.get("_size_ml") is not None:
        return False
    known = item_a if item_a.get("_size_ml") is not None else item_b
    # A name without a size almost always means the shop's standard bottle
    # (70cl-1L). So a miniature or a magnum on the other side, which a shop
    # always labels with its size, isn't treated as the same product -- this
    # is how a bare "Belvedere Pure Vodka" got merged with a 5cl miniature.
    if known.get("_size_ml") is not None and known.get("_pack_count", 1) == 1:
        if known["_size_ml"] < 500 or known["_size_ml"] > 1000:
            return True
    pa, pb = item_a.get("price_bhd"), item_b.get("price_bhd")
    if not pa or not pb:
        return False
    return max(pa, pb) / min(pa, pb) > UNKNOWN_SIZE_MAX_RATIO


# Known-size price guard (2026-10-11): once A&E's bottle sizes started coming
# from its product pages, a few names that are identical but cover different
# wines also got identical sizes, so the size checks could no longer tell them
# apart. A real deal between shops is a 10-40% gap (GBI's online prices run
# about 20% under its shelf price), never 3x, so a gap above this ratio blocks
# the merge even when both sizes are known.
KNOWN_SIZE_MAX_RATIO = 3.0


def known_size_price_mismatch(item_a, item_b):
    pa, pb = item_a.get("price_bhd"), item_b.get("price_bhd")
    if not pa or not pb:
        return False
    return max(pa, pb) / min(pa, pb) > KNOWN_SIZE_MAX_RATIO


def _dedupe_key(item):
    """A stable identity for one item within a single retailer's own list.

    Duplicate rows fix (2026-09-15): GBI Express's crawler visits the site
    once per search term (e.g. "whisky", "gin", ...), and the same product
    page turns up under more than one term, so it gets scraped twice with
    two different URLs that point at the exact same page and differ only in
    a tracking query string: ".../the-famous-grouse-scotch-whisky-75-cl
    ?search=whisky&page=3" and the same path "?search=gin&page=12". Using
    the URL as-is for de-duping never caught this, since the two URLs
    genuinely aren't identical text, which is why "The Famous Grouse Scotch
    Whisky 75cl" (and others) were showing up as two separate rows on the
    site with the same price. Fixed by stripping the query string (and any
    #fragment) before comparing, so both crawls of the same page collapse
    into one."""
    url = item.get("url")
    if url:
        parts = urlsplit(url)
        # Product-number fix (2026-10-11): GBI and NHSC address some
        # products as ".../index.php?route=product/product&product_id=1121"
        # or ".../wines-wine?product_id=2458", where the product number IS
        # the query string. Stripping the whole query made every such product
        # look identical, so all but one were silently dropped (20 at GBI,
        # 22 at NHSC on 11 Oct). The product_id is now kept; tracking params
        # like ?search=...&page=... are still ignored.
        pid = parse_qs(parts.query).get("product_id")
        base = parts._replace(query="", fragment="").geturl()
        return f"{base}#product_id={pid[0]}" if pid else base
    return item["name"]


# Not drinks (2026-10-11): GBI and NHSC also sell greeting cards, bottle
# bags, gift boxes, corkscrews, glasses and decanters. These are dropped
# before matching so they never appear as products. A "gift box" is only
# dropped when its name names no drink at all, so a whisky gift set stays.
ACCESSORY_RE = re.compile(
    r"\b(greeting cards?|birthday cards?|thank you cards?|congratulations cards?|cards?$|"
    r"bottle bags?|gift bags?|carry bags?|corkscrews?|bottle openers?|wine openers?|"
    r"ice buckets?|bottle stoppers?|wine stoppers?|decanters?|glasses|glassware|wrapping)\b",
    re.IGNORECASE)
GIFT_BOX_RE = re.compile(r"\bgift box(es)?\b", re.IGNORECASE)


def is_accessory(name):
    if ACCESSORY_RE.search(name):
        return True
    if GIFT_BOX_RE.search(name) and guess_category_strict is not None and guess_category_strict(name) is None:
        return True
    return False


def _same_listing_key(item):
    """Exact name (spacing/case tidied) + price. NHSC lists some products on
    two category pages under two different addresses (e.g. "J.C Le Roux La
    Fleurette Rose 75cl" under both Wine and Sparkling), which showed as two
    identical cards. Same shop + same full name + same price = one product."""
    return (" ".join(item["name"].lower().split()), item.get("price_bhd"))


def _same_name_key(item):
    """Name with case, apostrophes, punctuation, "&" vs "and" and a bare
    "bottle"/"btl" tidied away. Used only within one shop's own list."""
    name = unicodedata.normalize("NFD", item["name"].lower())
    name = "".join(ch for ch in name if not unicodedata.combining(ch))
    name = re.sub(r"['’`]", "", name).replace("&", " and ")
    name = re.sub(r"[^a-z0-9.%]+", " ", name)
    words = [w for w in name.split() if w not in ("bottle", "btl")]
    return " ".join(words)


# A&E bottle sizes (2026-10-11): ae.py reads each product's own page once for
# its "Packing" size and keeps it in data/ae_sizes.json ({url path: "75cl"}),
# because most A&E names leave the size out. Adding it to the name here gives
# those products a size on the card, a price per litre, and a fair chance of
# matching the same bottle at another shop.
AE_SIZES_PATH = DATA_DIR / "ae_sizes.json"


def add_known_sizes(items):
    try:
        sizes = json.loads(AE_SIZES_PATH.read_text())
    except Exception:
        return items
    for item in items:
        if extract_size_ml(item["name"]) is not None or not item.get("url"):
            continue
        packing = (sizes.get(unquote(urlsplit(item["url"]).path)) or "").strip()
        if packing and extract_size_ml(packing) is not None:
            item["name"] = f"{item['name']} {packing}"
    return items


def load_retailer(key):
    path = DATA_DIR / RETAILER_FILES[key]
    if not path.exists():
        return []
    items = json.loads(path.read_text())
    if key == "ae":
        items = add_known_sizes(items)
    # De-dupe within one retailer's own list (a search-based crawl can surface
    # the same product under more than one search term).
    seen = set()
    seen_listing = {}
    seen_product = {}
    deduped = []
    for item in items:
        if is_accessory(item["name"]):
            continue
        dedup_key = _dedupe_key(item)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        item["_norm"] = normalize(item["name"])
        item["_sig_words"] = significant_words(item["_norm"])
        item["_size_ml"] = extract_size_ml(item["name"])
        item["_pack_count"] = extract_pack_count(item["name"])
        listing_key = _same_listing_key(item)
        # Same shop, same product (2026-10-13): GBI lists "Woodbridge Pinot
        # Grigio 75cl" on two pages with two product codes and two prices
        # (6.400 and 7.600 promo). Two listings in ONE shop whose names are
        # the same apart from case, punctuation, "&"/"and" or a bare
        # "Bottle" become one card with the cheaper price. Deliberately
        # stricter than the cross-shop test: inside one shop, a different
        # word ("Gin"/"Vodka", "Cans"/"Bottles", "Extra Anejo") means a
        # different product.
        product_key = _same_name_key(item)
        kept = seen_listing.get(listing_key) or seen_product.get(product_key)
        if kept is not None:
            # Keep one card, but don't lose what the second listing told us:
            # a sparkling wine listed under both Wine and Sparkling keeps
            # Champagne & Sparkling Wines, it counts as in stock if either
            # listing says so, and the cheaper buyable price wins.
            if item.get("category") == "Champagne":
                kept["category"] = "Champagne"
            item_buyable = item.get("in_stock", True) is not False and (item.get("price_bhd") or 0) > 0
            kept_buyable = kept.get("in_stock", True) is not False and (kept.get("price_bhd") or 0) > 0
            if item_buyable and (not kept_buyable or item["price_bhd"] < kept["price_bhd"]):
                for field in ("price_bhd", "in_stock", "url"):
                    if field in item:
                        kept[field] = item[field]
            continue
        seen_listing[listing_key] = item
        seen_product[product_key] = item
        deduped.append(item)
    return deduped


def cluster(retailer_items):
    """retailer_items: dict of retailer_key -> list of items (each with _norm).
    Returns a list of clusters, each a dict retailer_key -> item (or absent)."""
    pool = []
    for key, items in retailer_items.items():
        for item in items:
            pool.append((key, item))

    clusters = []
    used = set()
    for i, (key_a, item_a) in enumerate(pool):
        if i in used:
            continue
        cluster_map = {key_a: item_a}
        used.add(i)
        for j, (key_b, item_b) in enumerate(pool):
            if j in used or key_b in cluster_map:
                continue
            if words_conflict(item_a["_sig_words"], item_b["_sig_words"]):
                # The two names' significant words aren't exactly the same
                # set -- either a word was swapped for a different one (e.g.
                # "Black" Label vs "Blue" Label) or one side simply has an
                # extra word the other doesn't (e.g. a bare "Chivas Regal
                # 75cl" vs a specific "...12YO..." or "...Ultis..."
                # bottling). See the "Exact-match-only rewrite" note above --
                # only two names that reduce to the identical significant-
                # word set (after generic words and age phrasing are
                # normalised away) are treated as the same product.
                continue
            if whisky_type_conflict(item_a.get("name", ""), item_b.get("name", "")):
                continue
            if sizes_conflict(item_a["_size_ml"], item_b["_size_ml"]):
                # Same-ish name, but a 75cl bottle and a 1L bottle are not
                # the same product -- see the "Size-blind matching fix" note.
                continue
            if unknown_size_price_mismatch(item_a, item_b):
                # One name says no size at all, and the prices are far apart:
                # most likely a different bottle size (a bare "Bombay Sapphire
                # Gin" at 35.420 is the 1L, not the 75cl at 20.025). See the
                # "Unknown-size price guard" note on the function.
                continue
            if known_size_price_mismatch(item_a, item_b):
                # Same name and same stated size, but one shop charges several
                # times the other: almost certainly two different products
                # sold under one short name (A&E's premium Robert Mondavi
                # Cabernet at 60.700 vs GBI's everyday one at 8.400). See
                # KNOWN_SIZE_MAX_RATIO.
                continue
            if item_a["_pack_count"] != item_b["_pack_count"]:
                # A 6-pack and a 24-pack of the same drink are two different
                # things to actually buy -- see the "Pack-count fix" note.
                continue
            cluster_map[key_b] = item_b
            used.add(j)
        clusters.append(cluster_map)
    return clusters


def pick_category(display_name, cluster_map):
    """Re-categorise on merge (2026-10-10): the category is decided from
    the product NAME using _common.py's current keyword lists, so a keyword
    fix there applies on the very next run of this file. Only when the name
    says nothing at all (no keyword matched) does the category each
    retailer's own scraper recorded at scrape time get used instead -- some
    scrapers know the category from which search page an item came from,
    which is still better than the "Other Spirits" catch-all."""
    if guess_category_strict is not None:
        votes = [guess_category_strict(display_name)]
        votes += [guess_category_strict(item["name"]) for item in cluster_map.values()]
        votes = [v for v in votes if v]
        if votes:
            # The display name's own guess wins ties (it's listed first and
            # max() keeps the first of equal counts).
            best = max(votes, key=votes.count)
            # A sparkling wine is still a wine, so a name that only reads as
            # "Wine" (e.g. "J.C Le Roux La Fleurette Rosé") doesn't demote
            # a product a retailer's own scraper already filed under
            # Champagne & Sparkling Wines from its search page.
            if best == "Wine" and any(item.get("category") == "Champagne" for item in cluster_map.values()):
                return "Champagne"
            return best
    categories = [item.get("category") for item in cluster_map.values() if item.get("category")]
    return max(set(categories), key=categories.count) if categories else "Other Spirits"


# Boxed wine (2026-10-11): one of the three Wine sub-tabs (Bottled, Boxed,
# Fortified). A wine counts as boxed when it is sold as ONE pack holding
# more than 2.75 litres (shops list these as "Cask 3L", "5LTR Cask", "Bag
# in Box"...). Big-format glass bottles of 3L and up (Jeroboam, Rehoboam,
# Methuselah...) are still bottled wine, so those names are excluded.
BOX_WINE_MIN_ML = 2750
BIG_BOTTLE_RE = re.compile(
    r"\b(magnum|double magnum|jeroboam|rehoboam|methuselah|methuselem|imperiale|imperial bottle|"
    r"salmanazar|balthazar|nebuchadnezzar)\b", re.IGNORECASE)
BOX_SPIRIT_RE = re.compile(
    r"\b(whisky|whiskey|scotch|bourbon|rum|rhum|gin|vodka|brandy|cognac|tequila|liqueur|"
    r"beer|lager|ale|cider|keg|water|juice)\b", re.IGNORECASE)
BOX_WINE_WORD_RE = re.compile(
    r"\b(cask|box|bag in box|bib|wine|red|white|rose|ros\u00e9|blush|sweet|dry|claret|"
    r"merlot|shiraz|cabernet|chardonnay|sauvignon|pinotage|chenin|grenache|colombard|"
    r"semillon|pinot|grand cru|stein|late harvest)\b", re.IGNORECASE)


ESTATE_RE = re.compile(r"\b(chateau|ch\u00e2teau|domaine|clos|castello|tenuta|schloss)\b", re.IGNORECASE)
BOX_PACK_RE = re.compile(r"\b(cask|box|bag in box|bib|carton)\b", re.IGNORECASE)


def cluster_size_ml(display_name, cluster_map):
    """The bottle/pack size for this product: from the name visitors see,
    or failing that from any retailer's own name for it."""
    size = extract_size_ml(display_name)
    if size is None:
        for item in cluster_map.values():
            size = extract_size_ml(item["name"])
            if size is not None:
                break
    return size


def is_box_wine(display_name, category, cluster_map):
    if category not in ("Wine", "Other Spirits"):
        return False
    size = cluster_size_ml(display_name, cluster_map)
    if size is None or size <= BOX_WINE_MIN_ML:
        return False
    if extract_pack_count(display_name) != 1:
        return False
    if BIG_BOTTLE_RE.search(display_name) or BOX_SPIRIT_RE.search(display_name):
        return False
    # A named estate at 3L ("Chateau Patache d'Aux Medoc 3L") is a big glass
    # bottle, not a box, unless the name itself says cask/box.
    if ESTATE_RE.search(display_name) and not BOX_PACK_RE.search(display_name):
        return False
    # A wine-category name over 2.75L is enough; an "Other Spirits" one (no
    # wine keyword matched, e.g. "Pearly Bay Red Cask 3L") also needs a
    # wine-ish word so a big jug of something else isn't swept in.
    return category == "Wine" or bool(BOX_WINE_WORD_RE.search(display_name))


def build_product_row(idx, cluster_map):
    # Prefer the longest name as the display name (tends to carry the most detail).
    display_name = max((item["name"] for item in cluster_map.values()), key=len)
    # Only the encoding junk is tidied out of the name visitors see -- NOT
    # the accent folding clean_text() also does for matching -- because
    # favourites and price history are both keyed by this exact name, and
    # rewriting "Château ..." to "Chateau ..." would orphan both.
    display_name = re.sub(r"\s+", " ", display_name.replace("Â\xa0", " ").replace("\xa0", " ")).strip()
    category = pick_category(display_name, cluster_map)
    if is_box_wine(display_name, category, cluster_map):
        category = "Box Wine"

    row = {"id": idx, "name": display_name, "category": category}

    # Price-per-litre (2026-10-05): reuses the SAME size/pack parser this
    # file already runs on every name for cluster-matching purposes
    # (extract_size_ml/extract_pack_count, above), rather than writing a
    # second one -- a product's bottle size isn't something these two
    # parsers could disagree on without also breaking the matching they
    # already do. None when the name states no size at all (about 1 in 6
    # of this catalogue -- mostly premium spirits like "Glenfiddich 18 Year
    # Old Single Malt Scotch Whisky" that never print a volume), so the
    # frontend just omits the per-litre figure for those rather than
    # guessing a standard bottle size and risking a wrong number.
    # The size comes from the display name, or failing that from any
    # shop's own name for the same bottle (2026-11-09), so a card whose
    # longest name happens to leave the size out still gets a per-litre price.
    size_ml = cluster_size_ml(display_name, cluster_map)
    row["volume_litres"] = round(size_ml * extract_pack_count(display_name) / 1000, 4) if size_ml is not None else None

    carried_by, missing_from, out_of_stock_at = [], [], []
    for key in RETAILER_FILES:
        item = cluster_map.get(key)
        row[key] = item["price_bhd"] if item else None
        # in_stock is True/False when the retailer's own scraper knows either
        # way, or None when this retailer doesn't carry/match the product at
        # all (no item in this cluster), so the frontend can tell "carried
        # but out of stock" apart from "not carried here".
        row[f"{key}_in_stock"] = item.get("in_stock", True) if item else None
        # The shop's own promotion label and crossed-out price, when its
        # scraper read one (A&E/GBI, 2026-11-29), e.g. "Friday Sale", 38.660.
        row[f"{key}_promo"] = item.get("promo") if item else None
        row[f"{key}_was"] = item.get("was_bhd") if item else None
        row[f"{key}_url"] = (item.get("url") if item else None) or {
            "bmmi": "https://www.bmmishops.com",
            "ae": "https://www.africanandeastern.com",
            "gbi": "https://www.gbiexpress.com",
            "nhsc": "https://www.nhscbahrain.com",
        }[key]
        if item and item.get("in_stock", True) is False:
            out_of_stock_at.append(RETAILER_LABELS[key])
        (carried_by if item else missing_from).append(RETAILER_LABELS[key])

    notes = []
    if missing_from:
        notes.append(f"Not carried by {', '.join(missing_from)} (or not matched by name).")
    if out_of_stock_at:
        notes.append(f"Currently out of stock at {', '.join(out_of_stock_at)}.")
    row["note"] = " ".join(notes) if notes else "Carried by all 4 retailers."
    return row


# Bahrain Duty Free (2026-11-09): an extra line at the bottom of a card, not
# a fifth shop box. scrapers/dutyfree.py reads the Arrivals liquor list into
# data/dutyfree.json. Duty Free never creates a card of its own, and never
# counts towards best_price() (so not the green "cheapest" price, the
# savings badge or price history): only travellers can buy there.
DUTYFREE_PATH = DATA_DIR / "dutyfree.json"
# Duty Free adds "Wine"/"Champagne" to nearly every name ("Cloudy Bay Pinot
# Noir Wine 75cl"); the shops mostly don't. Ignored for this match only.
DUTYFREE_EXTRA_WORDS_RE = re.compile(r"\b(wine|champagne)\b", re.IGNORECASE)
# When Duty Free has no bottle of the same size (it mostly sells 1L where the
# shops sell 75cl), the nearest full-size bottle is shown instead, with its
# size written on the line. Miniatures are never compared with full bottles.
DUTYFREE_MIN_FULL_ML = 500
# ...and only a close size: 70cl or 75cl against 1L is fine, but a 1.5L,
# 3L or 4.5L bottle is never shown next to Duty Free's 1L.
DUTYFREE_MAX_SIZE_RATIO = 1.45


def _dutyfree_words(name):
    return significant_words(normalize(DUTYFREE_EXTRA_WORDS_RE.sub(" ", name)))


def load_duty_free():
    try:
        items = json.loads(DUTYFREE_PATH.read_text())
    except Exception:
        return []
    out = []
    for item in items:
        if not item.get("name") or not (item.get("price_bhd") or 0) > 0 or is_accessory(item["name"]):
            continue
        size = extract_size_ml(item["name"])
        if size is None:
            continue  # no size, no safe comparison
        item["_words"] = frozenset(_dutyfree_words(item["name"]))
        item["_size_ml"] = size
        item["_pack_count"] = extract_pack_count(item["name"])
        item["_size_label"] = f"{size / 1000:g}L" if size >= 1000 else f"{size / 10:g}cl"
        out.append(item)
    return out


def index_duty_free(df_items):
    by_words = {}
    for item in df_items:
        by_words.setdefault(item["_words"], []).append(item)
    return by_words


def attach_duty_free(row, display_name, cluster_map, df_by_words):
    """Adds dutyfree_* fields to the row when Duty Free sells this bottle."""
    if not df_by_words:
        return
    size = cluster_size_ml(display_name, cluster_map)
    if size is None:
        return
    pack = extract_pack_count(display_name)
    candidates = []
    for words in {frozenset(_dutyfree_words(item["name"])) for item in cluster_map.values()}:
        candidates.extend(df_by_words.get(words, []))
    candidates = [c for c in candidates if c["_pack_count"] == pack and c.get("in_stock", True) is not False]
    same = [c for c in candidates if not sizes_conflict(size, c["_size_ml"])]
    if same:
        pick = min(same, key=lambda c: c["price_bhd"])
    else:
        if size < DUTYFREE_MIN_FULL_ML:
            return
        full = [c for c in candidates if c["_size_ml"] >= DUTYFREE_MIN_FULL_ML
                and max(c["_size_ml"], size) / min(c["_size_ml"], size) <= DUTYFREE_MAX_SIZE_RATIO]
        if not full:
            return
        # Closest size; on a tie, the bigger bottle (better value per litre).
        pick = min(full, key=lambda c: (abs(c["_size_ml"] - size), -c["_size_ml"], c["price_bhd"]))
    row["dutyfree"] = pick["price_bhd"]
    row["dutyfree_url"] = pick.get("url") or "https://bdutyfree.com/arrival/liquor.html"
    row["dutyfree_size"] = pick["_size_label"]
    row["dutyfree_litres"] = round(pick["_size_ml"] * pick["_pack_count"] / 1000, 4)
    row["dutyfree_same_size"] = bool(same)


def best_price(row):
    """The lowest *currently buyable* price across all 4 retailers for this
    product, or None if nobody has it in stock right now. Mirrors the same
    in-stock-only "lowest price" rule index.html already uses for its own
    green-highlight, so the history built here lines up with what a visitor
    actually sees on the card."""
    prices = [
        row[key] for key in RETAILER_FILES
        if row.get(key) is not None and row.get(f"{key}_in_stock", True) is not False
    ]
    return min(prices) if prices else None


def update_price_history(products):
    """Reads data/price_history.json, appends today's best_price() for every
    product, trims old entries, writes it back, and stamps each row in
    `products` (in place) with price_trend / price_last_seen /
    price_weeks_tracked / price_is_lowest_ever.

    Re-running the scrape twice in one day (a manual re-trigger from the
    Actions tab) overwrites today's entry instead of adding a second one for
    the same date, so a retry can't make a product look like it changed
    price twice in one day when nothing actually happened between the two
    runs.

    A product whose name-matching shifts between runs (see the matching-fix
    notes above this file) will look like a "new" product here and lose its
    prior history, same known, accepted limitation as favourites keying on
    name instead of id.
    """
    today = datetime.now(timezone.utc).date().isoformat()

    history = {}
    if HISTORY_PATH.exists():
        try:
            history = json.loads(HISTORY_PATH.read_text())
        except (json.JSONDecodeError, OSError):
            # A corrupted/unreadable history file shouldn't block this
            # week's scrape from completing over what's only ever a "nice
            # to have" UI badge, not the core price data -- start fresh.
            history = {}

    for row in products:
        entries = history.get(row["name"], [])
        price_today = best_price(row)
        prior_entries = list(entries)  # snapshot BEFORE today's entry, for the trend comparison below

        if price_today is not None:
            if entries and entries[-1]["date"] == today:
                entries[-1]["price"] = price_today
                prior_entries = entries[:-1]
            else:
                entries.append({"date": today, "price": price_today})
                entries = entries[-HISTORY_MAX_ENTRIES:]
            history[row["name"]] = entries

        row["price_weeks_tracked"] = len(entries)
        if price_today is None or not prior_entries:
            row["price_trend"] = "new"
            row["price_last_seen"] = None
        else:
            last_price = prior_entries[-1]["price"]
            row["price_last_seen"] = last_price
            if price_today < last_price:
                row["price_trend"] = "down"
            elif price_today > last_price:
                row["price_trend"] = "up"
            else:
                row["price_trend"] = "same"

        # "Lowest ever" really means "lowest in the tracked window" (the
        # last HISTORY_MAX_ENTRIES weeks) -- fine for a "good time to buy"
        # signal, which only needs to be roughly right, not a perfect
        # all-time record.
        tracked_prices = [e["price"] for e in entries]
        row["price_is_lowest_ever"] = bool(tracked_prices) and price_today is not None and price_today <= min(tracked_prices)

    HISTORY_PATH.write_text(json.dumps(history, indent=2))
    print(f"Updated {HISTORY_PATH} ({len(history)} tracked products)")


def main():
    retailer_items = {key: load_retailer(key) for key in RETAILER_FILES}
    for key, items in retailer_items.items():
        print(f"{RETAILER_LABELS[key]}: {len(items)} scraped products")

    clusters = cluster(retailer_items)
    df_by_words = index_duty_free(load_duty_free())
    products = []
    for i, c in enumerate(clusters):
        row = build_product_row(i + 1, c)
        attach_duty_free(row, row["name"], c, df_by_words)
        products.append(row)
    print(f"Bahrain Duty Free price added to {sum(1 for p in products if 'dutyfree' in p)} products")
    # Most useful products first: ones carried by more retailers (real price
    # comparisons) ahead of single-retailer-only listings.
    products.sort(key=lambda p: sum(1 for k in RETAILER_FILES if p[k] is not None), reverse=True)
    for i, p in enumerate(products, 1):
        p["id"] = i

    update_price_history(products)  # stamps price_trend/etc onto each row before it's written below

    # Food pairing tags for the Drinks Planner's "What's on the menu?"
    # choice (round 33, 20 Nov 2026). Rules live in data/pairing_rules.json.
    # Wrapped so a mistake in the rules file can never stop prices updating.
    try:
        import pairing_tags
        pairing_tags.tag_products(products)
        print(f"Pairing tags added to {sum(1 for p in products if p.get('pairing_tags'))} products")
    except Exception as e:
        print(f"Pairing tags skipped: {e}")

    out_path = DATA_DIR / "products.json"
    out_path.write_text(json.dumps(products, indent=2))
    print(f"Merged into {len(products)} products -> {out_path}")

    last_updated_path = DATA_DIR / "last_updated.json"
    last_updated_path.write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat()}))
    print(f"Wrote {last_updated_path}")


if __name__ == "__main__":
    main()
