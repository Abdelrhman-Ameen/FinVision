"""Route supported historical figures to dated observations rather than prose search."""

from contextlib import closing
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
import re

from rag.data_tools.rag_library import DATA, connect_readonly, load_json, lookup_indicator, searchable
from .cash_plan import TRANSLATION


METRICS = (
    ("FP.CPI.TOTL.ZG", ("تضخم", "inflation", "cpi"), "التضخم السنوي لأسعار المستهلك",
     "eg-cbe-inflation"),
    ("PA.NUS.FCRF", ("دولار", "سعر الصرف", "exchange rate", "usd egp"), "متوسط سعر الصرف الرسمي السنوي",
     "eg-cbe-exchange"),
    ("NY.GDP.MKTP.KD.ZG", ("نمو الاقتصاد", "نمو الناتج", "gdp growth"), "نمو الناتج المحلي الحقيقي",
     "eg-wdi-gdp"),
    ("FR.INR.LEND", ("سعر الاقراض", "فائدة الاقراض", "lending rate", "lending interest"),
     "سعر الإقراض السنوي", "eg-cbe-interest"),
    (None, ("سعر الفايده", "سعر الفائده", "فايده البنك المركزي", "فائده البنك المركزي",
            "policy rate", "policy interest rate", "cbe rate"), "سعر فائدة البنك المركزي", "eg-cbe-interest"),
    (None, ("تعريفة الكهربا", "تعريفة الكهرباء", "electricity tariff"), "تعريفة الكهرباء", "eg-energy-tariff"),
)
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
COUNTRY_NAMES = {
    "EGY": ("مصر", "egypt", "مصري"),
    "MAR": ("مغرب", "morocco"), "TUN": ("تونس", "tunisia"),
    "JOR": ("اردن", "jordan"), "SAU": ("سعوديه", "saudi arabia"),
    "ARE": ("امارات", "الإمارات", "uae", "united arab emirates"),
    "DZA": ("جزائر", "algeria"), "LBN": ("لبنان", "lebanon"), "IRQ": ("عراق", "iraq"),
    "OMN": ("سلطنة عمان", "oman"), "QAT": ("قطر", "qatar"), "KWT": ("كويت", "kuwait"),
    "BHR": ("بحرين", "bahrain"), "TUR": ("تركيا", "turkey", "türkiye"),
    "KEN": ("كينيا", "kenya"), "NGA": ("نيجيريا", "nigeria"), "ZAF": ("جنوب افريقيا", "south africa"),
    "PAK": ("باكستان", "pakistan"), "IND": ("هند", "india"), "IDN": ("اندونيسيا", "indonesia"),
    "VNM": ("فيتنام", "vietnam"), "BRA": ("برازيل", "brazil"), "MEX": ("مكسيك", "mexico"),
    "USA": ("امريكا", "ولايات متحده", "united states", "usa"), "GBR": ("بريطانيا", "uk", "united kingdom"),
    "DEU": ("المانيا", "germany"), "ESP": ("اسبانيا", "spain"), "FRA": ("فرنسا", "france"),
}
CURRENT = (
    "النهارده", "النهاردة", "اليوم", "دلوقتي", "حاليا", "الحالي", "الحالية", "آخر قراءة", "اخر سعر",
    "أحدث قراءة", "اخر تحديث", "today", "now", "current", "latest",
)
DATED_DETAIL = (
    "يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو", "اغسطس", "سبتمبر", "اكتوبر",
    "نوفمبر", "ديسمبر", "شهري", "ربع سنوي", "ربعي", "يوم", "شهر", "نهاية السنة", "أول السنة",
    "daily", "monthly", "quarterly", "closing", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december",
)
INCOMPATIBLE = {
    "FP.CPI.TOTL.ZG": ("تضخم اساسي", "اساسي", "core inflation", "core cpi"),
    "PA.NUS.FCRF": ("يورو", "استرليني", "ريال", "درهم", "eur", "gbp", "sar", "aed",
                    "euro", "euros", "sterling", "yen", "rupee", "riyal", "dirham", "canadian dollar", "australian dollar",
                    "jpy", "cny", "cad", "aud", "دولار كندي", "دولار استرالي", "ين ياباني", "يوان",
                    "usd per egp", "dollars per egyptian pound", "سعر البيع", "سعر الشراء", "buy rate", "sell rate"),
    "NY.GDP.MKTP.KD.ZG": ("اسمي", "nominal"),
}
EXPLANATION = ("اثر", "تأثير", "ليه", "ازاي", "كيف", "ما سبب", "why", "impact", "effect", "what caused")
FORECAST = ("متوقع", "توقع", "توقعات", "forecast", "projected", "projection", "estimate for")
ANNUAL_TITLES = {
    "FP.CPI.TOTL.ZG": "Annual consumer price inflation",
    "PA.NUS.FCRF": "Annual average official exchange rate",
    "NY.GDP.MKTP.KD.ZG": "Real GDP growth",
    "FR.INR.LEND": "Annual lending interest rate",
}
YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b")
EGYPT_CPI_PERIOD = date(2026, 10, 1)
EGYPT_CPI_ID = f"eg-cbe-cpi-{EGYPT_CPI_PERIOD:%Y-%m}"
ENGLISH_MONTHS = ("january", "february", "march", "april", "may", "june",
                  "july", "august", "september", "october", "november", "december")
MONTH_NUMBERS = {name: index for names in (DATED_DETAIL[:12], ENGLISH_MONTHS)
                 for index, name in enumerate(names, 1)}
MONTH_WORD = "|".join(MONTH_NUMBERS)
DATED_DAY = re.compile(
    rf"(?<!\d)(?:(?P<iso_year>\d{{4}})[-/](?P<iso_month>\d{{1,2}})[-/](?P<iso_day>\d{{1,2}})"
    rf"|(?P<day>\d{{1,2}})(?:\s+(?P<month>{MONTH_WORD})\s+|[-/](?P<numeric_month>\d{{1,2}})[-/])(?P<year>\d{{4}})"
    rf"|(?P<us_month>{MONTH_WORD})\s+(?P<us_day>\d{{1,2}}),?\s+(?P<us_year>\d{{4}}))(?!\d)",
    re.I,
)


def specific_dates(text: str) -> set[date]:
    found = set()
    for match in DATED_DAY.finditer(text.translate(TRANSLATION).lower()):
        year = match["iso_year"] or match["year"] or match["us_year"]
        day = match["iso_day"] or match["day"] or match["us_day"]
        numeric_month = match["iso_month"] or match["numeric_month"]
        month = int(numeric_month) if numeric_month else MONTH_NUMBERS[match["month"] or match["us_month"]]
        try:
            found.add(date(int(year), month, int(day)))
        except ValueError:
            continue
    return found


def has_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    padded = " " + text + " "
    return any(" " + phrase + " " in padded for raw in phrases if (phrase := searchable(raw)))


@lru_cache(maxsize=1)
def economy_catalog():
    return load_json(DATA / "indicator_snapshot.json").get("economies", {})


def geography_label(code: str, arabic: bool) -> str:
    entry = economy_catalog().get(code)
    if entry:
        return entry["ar" if arabic else "en"]
    return COUNTRY_NAMES.get(code, (code, code))[0 if arabic else -1]


@lru_cache(maxsize=1)
def geography_aliases():
    names = {}
    for code in sorted(COUNTRY_NAMES.keys() | economy_catalog().keys()):
        values = {*COUNTRY_NAMES.get(code, ()), *economy_catalog().get(code, {}).values()}
        for alias in values:
            normalized = searchable(alias)
            if normalized:
                names.setdefault(normalized, set()).add(code)
            if normalized and re.search(r"[ء-ي]", alias):
                names.setdefault("و" + normalized, set()).add(code)
    unique = {name: next(iter(codes)) for name, codes in names.items() if len(codes) == 1}
    pattern = re.compile(r"(?<!\S)(?:" + "|".join(map(re.escape, sorted(unique, key=lambda item: (-len(item), item)))) + r")(?!\S)")
    return unique, pattern


def named_countries(question: str) -> list[str]:
    aliases, pattern = geography_aliases()
    return list(dict.fromkeys(aliases[item[0]] for item in pattern.finditer(searchable(question))))


def infer_country(question: str, default: str) -> str:
    countries = named_countries(question)
    return countries[0] if len(countries) == 1 else default


def _mentioned_months(dated, normalized):
    months = {i for i, names in enumerate(zip(DATED_DETAIL[:12], ENGLISH_MONTHS), 1) if has_phrase(normalized, names)}
    months.update(map(int, re.findall(r"\b(?:شهر\s+|20\d{2}[-/])(0?[1-9]|1[0-2])\b", dated)))
    return months


def egypt_cpi_snapshot_cutoff(question: str, country: str, today: date | None = None) -> date | None:
    """Use the existing monthly observation for a current-year or in-progress month request."""
    today = today or date.today()
    if country != "EGY" or set(named_countries(question)) - {"EGY"}:
        return None
    dated = question.translate(DIGITS)
    normalized = searchable(dated)
    if (not has_phrase(normalized, METRICS[0][1]) or has_phrase(
        normalized, EXPLANATION + ("متوقع", "توقعات", "تراكمي", "متوسط", "من يناير", "عام كامل",
                                   "forecast", "projected", "cumulative", "average", "full year",
                                   "دواجن", "فراخ", "ريف", "poultry", "rural")
    )):
        return None
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", dated))
    if years != {str(today.year)}:
        return None
    target = date(today.year, today.month, 1)
    if EGYPT_CPI_PERIOD >= target or (target.year - EGYPT_CPI_PERIOD.year) * 12 + target.month - EGYPT_CPI_PERIOD.month != 1:
        return None
    months = _mentioned_months(dated, normalized)
    if months:
        if months == {today.month}:
            return today
        return None
    if has_phrase(normalized, CURRENT + ("وصل", "بلغ", "حتى", "لحد", "as of", "through", "so far")):
        return today
    return None


def recent_egypt_cpi(question: str, country: str) -> bool:
    if country != "EGY" or set(named_countries(question)) - {"EGY"}:
        return False
    normalized = searchable(question.translate(DIGITS))
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", normalized))
    if years and years != {"2026"}:
        return False
    if has_phrase(normalized, EXPLANATION + ("دواجن", "فراخ", "كيلو", "ريف", "ريفي", "rural", "poultry")):
        return False
    if not has_phrase(normalized, METRICS[0][1]):
        return False
    if re.search(r"\b2026-10(?:-\d{2})?\b", question.translate(DIGITS)):
        return not re.search(r"\b2026-10-\d{2}\b", question.translate(DIGITS))
    months = _mentioned_months(question.translate(DIGITS), normalized)
    if months:
        return months == {EGYPT_CPI_PERIOD.month}
    return has_phrase(normalized, CURRENT + ("اخر تضخم", "احدث تضخم"))


def recent_egypt_source(question: str, country: str) -> str | None:
    if recent_egypt_cpi(question, country):
        return EGYPT_CPI_ID
    if country != "EGY" or set(named_countries(question)) - {"EGY"}:
        return None
    dated = question.translate(DIGITS)
    normalized = searchable(dated)
    if has_phrase(normalized, EXPLANATION):
        return None
    if re.search(r"\b2025\s*[/–-]\s*(?:20)?26\b", dated) and has_phrase(
        normalized, METRICS[2][1] + ("الناتج المحلي", "نمو مصر", "نمو المطاعم والفنادق", "gdp")
    ):
        return "eg-mped-activity-2026"
    if has_phrase(normalized, METRICS[4][1] + ("سعر الإيداع لليلة واحدة", "overnight rate")) and (
        has_phrase(normalized, CURRENT + ("نوفمبر 2026", "november 2026"))
        and not re.search(r"\b(?:19\d{2}|20(?!26\b)\d{2})\b", dated)
    ):
        return "eg-cbe-policy-2026-11"
    return None


@dataclass(frozen=True)
class IndicatorMatch:
    reference: str
    message: str = ""
    records: tuple[dict, ...] = ()


def known_metrics(question: str):
    normalized = searchable(question)
    return [metric for metric in METRICS if has_phrase(normalized, metric[1])]


def annual_request(question: str, parent: str, *, arabic: bool) -> str:
    """Inherit absent fields in a scoped request for dated annual observations."""
    normalized = searchable(question)
    if (has_phrase(normalized, EXPLANATION + FORECAST + CURRENT + DATED_DETAIL)
            or DATE.search(question.translate(DIGITS))):
        return ""
    metrics = known_metrics(question) or known_metrics(parent)
    if len(metrics) != 1:
        return ""
    code, _, title, _ = metrics[0]
    if code not in ANNUAL_TITLES or has_phrase(normalized, INCOMPATIBLE.get(code, ())):
        return ""
    inherited = question if known_metrics(question) else parent
    if (has_phrase(searchable(inherited), EXPLANATION + FORECAST + CURRENT + DATED_DETAIL + INCOMPATIBLE.get(code, ()))
            or DATE.search(inherited.translate(DIGITS))):
        return ""
    years = YEAR.findall(question.translate(DIGITS)) or YEAR.findall(parent.translate(DIGITS))
    countries = named_countries(question) or named_countries(parent)
    if not years or not countries or len(set(years)) * len(countries) > 4:
        return ""
    places = ", ".join(geography_label(country, arabic) for country in countries)
    years_text = ", ".join(dict.fromkeys(years))
    if arabic:
        return f"كام كان {title} في {places} في السنين {years_text}؟"
    return f"What was {ANNUAL_TITLES[code]} in {places} in {years_text}?"


def observation_pairs(question: str, countries: list[str], years: list[str]) -> list[tuple[str, str]]:
    """Keep separately specified country/year observations paired within a comparison."""
    if len(countries) > 1 and len(years) > 1:
        text = searchable(question.translate(DIGITS))
        aliases, pattern = geography_aliases()
        fields = sorted(
            [(match.start(), "country", aliases[match[0]]) for match in pattern.finditer(text)]
            + [(match.start(), "year", match[0]) for match in YEAR.finditer(text)],
        )
        if len(fields) == len(countries) + len(years) and len(countries) == len(years):
            pairs = []
            for first, second in zip(fields[::2], fields[1::2], strict=True):
                values = {first[1]: first[2], second[1]: second[2]}
                if values.keys() != {"country", "year"}:
                    break
                pairs.append((values["country"], values["year"]))
            else:
                return list(dict.fromkeys(pairs))
    return [(country, year) for country in countries for year in years]


def indicator_match(database: Path, question: str, country: str, *, current_turn: str = "") -> IndicatorMatch | None:
    focus = current_turn or question
    arabic = bool(re.search(r"[ء-ي]", focus))
    normalized = searchable(question)
    if has_phrase(normalized, EXPLANATION + FORECAST):
        return None
    found = known_metrics(question)
    if len(found) != 1:
        return None
    code, _, title_ar, reference = found[0]
    as_ascii = question.translate(DIGITS)
    years = sorted(set(YEAR.findall(as_ascii)))
    countries = named_countries(focus) or named_countries(question) or [country]
    egypt_reference = reference if countries == ["EGY"] else ""
    looks_like_undated_quote = not years and code == "PA.NUS.FCRF" and re.search(r"\b(?:بكام|كام|كم)\b", question)
    date_requested = DATE.search(as_ascii)
    if (not date_requested and has_phrase(normalized, CURRENT)) or looks_like_undated_quote:
        return IndicatorMatch(
            egypt_reference, "المتاح عندي بيانات مؤرخة، والقراءة الحالية محتاجة تتراجع من المصدر الرسمي." if arabic else "I have dated observations. Check the official source for a current quote."
        )
    if not years:
        return None
    if not code or has_phrase(normalized, DATED_DETAIL + INCOMPATIBLE.get(code, ())) or date_requested:
        return IndicatorMatch(
            egypt_reference, "البيانات السنوية المتاحة عندي لا تكفي لتحديد الرقم لنوع السعر أو الفترة دي." if arabic else "The annual series does not establish a figure for that rate type or period."
        )
    pairs = observation_pairs(question, countries, years)
    if len(pairs) > 4:
        return IndicatorMatch(egypt_reference, "حدد لحد أربع مقارنات حسب البلد والسنة في السؤال الواحد." if arabic else "Please choose up to four country-year pairs per question.")
    records, missing = [], []
    with closing(connect_readonly(database)) as connection:
        for named, year in pairs:
            try:
                observed = lookup_indicator(connection, code, named, int(year))
            except ValueError:
                missing.append(f"{named} {year}")
                continue
            title = title_ar if arabic else ANNUAL_TITLES[code]
            if arabic:
                unit = {"annual percent":"٪", "percent":"٪", "LCU per USD period average":"وحدة عملة محلية لكل دولار أمريكي"}.get(observed["unit"], observed["unit"])
                text = (
                    f"{title} في {geography_label(named, True)} لسنة {year}: {observed['value']:.8g} {unit}. "
                    f"المصدر الأصلي: {observed['source_organization']}. "
                    f"تاريخ تحديث السلسلة في النسخة: {observed['source_last_updated']}."
                )
            else:
                text = (f"{title} in {geography_label(named, False)} ({named}) in {year}: "
                        f"{observed['value']:.8g} {observed['unit']}. "
                        f"Series updated: {observed['source_last_updated']}.")
            records.append({
                "id": f"wdi-{code.lower()}-{named.lower()}-{year}",
                "document_id": f"wdi-{code}-{named}-{year}",
                "kind": "official_observation", "origin": "indicator", "title": title,
                "published": year, "locator": f"WDI {code} · {named} · {year}",
                "source": observed["source"], "scope": "قراءة سنوية مؤرخة", "text": text,
            })
    message = f"القراءة غير متاحة في البيانات الحالية للفترات دي ({'، '.join(missing)})." if missing else ""
    if missing and not arabic:
        message = f"No observation in this snapshot for {', '.join(missing)}."
    return IndicatorMatch(egypt_reference, message, tuple(records))
