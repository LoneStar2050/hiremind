"""Decide whether a job's location is in a region we cover, and make sure it names the country.

Company boards write "Auckland", "Auckland, NZ" or "AU: Melbourne: (260 Burwood Rd)". Adding the country lets a
search for "New Zealand" find all of them.
"""
import re

# country -> how it, or its main cities, appear in locations. New Zealand has the fullest list.
COUNTRIES = {
    "New Zealand": r"new zealand|nz|aotearoa|auckland|wellington|christchurch|dunedin|tauranga|queenstown|hamilton|"
                   r"napier|hastings|palmerston north|rotorua|whang[aā]rei|invercargill|lower hutt|upper hutt|petone|"
                   r"porirua|new plymouth|taup[oō]|w[aā]naka|blenheim|gisborne|timaru|waihi|macraes|m[aā]hia|m[aā]ngere|"
                   r"canterbury|otago|waikato|bay of plenty|hawke'?s bay|taranaki|northland|southland|reefton",
    "Australia": r"australia|au|anz|sydney|melbourne|brisbane|perth|adelaide|canberra|hobart|darwin|gold coast|"
                 r"new south wales|nsw|victoria|queensland|tasmania",
    "India": r"india|bangalore|bengaluru|mumbai|hyderabad|pune|chennai|delhi|gurgaon|gurugram|noida|kolkata|ahmedabad|"
             r"kochi|jaipur|indore|coimbatore|karnataka|maharashtra|telangana|tamil nadu|haryana",
    "United Kingdom": r"united kingdom|uk|gb|england|scotland|wales|london|manchester|edinburgh|bristol|leeds|glasgow",
    "Ireland": r"ireland|dublin|cork", "Germany": r"germany|deutschland|berlin|munich|münchen|hamburg|cologne|köln|"
                                                  r"frankfurt|düsseldorf|stuttgart|leipzig",
    "Netherlands": r"netherlands|nederland|amsterdam|rotterdam|utrecht|eindhoven|the hague",
    "France": r"france|paris|lyon|marseille|toulouse|nantes|bordeaux|lille",
    "Spain": r"spain|españa|madrid|barcelona|valencia|malaga|málaga", "Portugal": r"portugal|lisbon|lisboa|porto",
    "Italy": r"italy|italia|milan|milano|rome|turin", "Switzerland": r"switzerland|zurich|zürich|geneva|lausanne|basel",
    "Austria": r"austria|vienna|wien", "Belgium": r"belgium|brussels|antwerp|ghent",
    "Sweden": r"sweden|stockholm|gothenburg|malmö", "Denmark": r"denmark|copenhagen|aarhus",
    "Norway": r"norway|oslo", "Finland": r"finland|helsinki", "Poland": r"poland|warsaw|krakow|kraków|wroclaw|wrocław",
    "Czechia": r"czechia|czech republic|prague|brno", "Romania": r"romania|bucharest|cluj",
    "Hungary": r"hungary|budapest", "Greece": r"greece|athens", "Estonia": r"estonia|tallinn",
    "Lithuania": r"lithuania|vilnius", "Latvia": r"latvia|riga", "Bulgaria": r"bulgaria|sofia",
    "Croatia": r"croatia|zagreb", "Serbia": r"serbia|belgrade", "Luxembourg": r"luxembourg",
    "Europe": r"europe|emea|eu",
}
_COUNTRIES = {name: re.compile(rf"(?<!\w)(?:{p})(?!\w)", re.IGNORECASE) for name, p in COUNTRIES.items()}

# Same city names elsewhere: Hamilton in Ontario, Dublin in Ohio, Melbourne in Florida...
_ELSEWHERE = re.compile(
    r"(?<!\w)(usa|u\.s\.|united states|canada|ontario|ohio|california|texas|florida|brazil|mexico|singapore)(?!\w)",
    re.IGNORECASE)
_ELSEWHERE_CODE = re.compile(  # case-sensitive, so "in" and "or" stay ordinary words
    r"(,\s*|^)(US|CAN|A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKRN]|PA|RI|S[CD]|"
    r"T[NX]|UT|V[AT]|W[AIVY]|BC|QC)\s*($|[-(])")


# Short forms that settle the country even when the city name exists in several ("Hamilton, GB")
_CODES = {"New Zealand": "NZ", "Australia": "AU", "India": "IN", "United Kingdom": "UK|GB", "Germany": "DE",
          "Netherlands": "NL", "France": "FR", "Ireland": "IE", "Spain": "ES"}
_EXPLICIT = {name: re.compile(rf"(?<!\w)(?:(?i:{re.escape(name)})|{_CODES.get(name, '(?!)')})(?!\w)")
             for name in COUNTRIES}


def _country(part: str) -> str | None:
    for patterns in (_EXPLICIT, _COUNTRIES):  # a named country beats a city name
        for name, p in patterns.items():
            if p.search(part):
                return name
    return None


def _tidy(part: str, country: str) -> str:
    """"NZ: Wellington: Xero One (19 Taranaki St)" -> "Wellington, Xero One, New Zealand"."""
    part = re.sub(r"\([^)]*\)", " ", part)
    out = []
    for piece in re.split(r"\s*[,:]\s*|\s+-\s+", part):
        piece = " ".join(piece.split()).strip(" -")
        if piece and piece != country and piece not in _CODES.get(country, "").split("|") and piece not in out:
            out.append(piece)
    return ", ".join([*out, country])


def locate(location: str | None) -> str | None:
    """The part of a location that is in our regions, with the country named. None if none of it is."""
    kept = []
    for part in re.split(r"\s*(?:;|\n|•|\bor\b)\s*", location or ""):
        part = part.replace("|", ",")
        country = _country(part)
        if country is None:
            continue
        named = re.search(rf"(?<!\w){re.escape(country)}(?!\w)", part, re.IGNORECASE)
        if not named and _ELSEWHERE.search(part):  # "Plymouth, IN, United States" is Indiana, not India
            continue
        if not _EXPLICIT[country].search(part) and _ELSEWHERE_CODE.search(part):
            continue
        label = _tidy(part, country)
        if label not in kept:
            kept.append(label)
    # "Auckland, New Zealand; New Zealand": the bare country adds nothing
    kept = [k for k in kept if not any(other.endswith(f", {k}") for other in kept)]
    return "; ".join(kept)[:255] or None


def our_countries_first(countries: str) -> str:
    """Remote jobs can list 40 countries. Put ours first so they aren't cut off."""
    names = [c.strip() for c in countries.split(",") if c.strip()]
    first = [c for c in ("New Zealand", "Australia", "India") if c in names]
    text = ", ".join([*first, *(n for n in names if n not in first)])
    return text if len(text) <= 255 else text[:255].rsplit(",", 1)[0]
