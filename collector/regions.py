"""The regions, their queues and where their schedules come from, in the order the sources are tried.

Mirrors core/src/main/kotlin/app/wattlo/Data.kt of the app (the enum Region). A source id is one of:
  yasno       the planned-outages JSON of the YASNO web app (needs yasno=(region id, operator id))
  dtek_data   the JSON files of github.com/Baskerville42/outage-data-ua (needs data_file)
  oe_data     the JSON files of github.com/yaroslav2901/OE_OUTAGE_DATA (needs data_file)
  voe_data    the JSON file of github.com/vn-progr/gpv-voe-vinnytsia (needs data_file)
  svitlobot   a mirror: the JSON files of github.com/Svitlobot-official/timetables, a file per queue (needs svitlobot=folder)
  telegram    the public preview (t.me/s/<channel>) of the official Telegram channel of the operator, when it posts
              the schedule as text "Черга 1.1: 12-14, 16-18" (needs telegram=channel)
  bezsvitla   the page of the region on bezsvitla.com.ua (every region has one). Since 2026-12-20 the site asks for a
              browser check and refuses the collector, so it is the last resort of every chain.
  poe         poe.pl.ua, the official schedule of Poltava region. The site does not answer to requests from abroad
              (GitHub's runners are in the USA), so it is asked through a Ukrainian proxy (see sources.http_post_poe);
              without the proxy, or when it fails, the next source of the region is used.
"""
import os
from dataclasses import dataclass
from typing import Optional, Tuple

TWELVE = [f"{q}.{n}" for q in range(1, 7) for n in (1, 2)]
KYIV_QUEUES = [f"{i}.1" for i in range(1, 61)]
DNEM_QUEUES = [f"{i}.1" for i in range(1, 19)]  # DTEK Dnipro networks (YASNO operator 301): 18 queues, no X.2
TERNOPIL_QUEUES = TWELVE + ["7.2", "12.2"]
CHERNIVTSI_QUEUES = [str(i) for i in range(1, 13)]


@dataclass(frozen=True)
class Region:
    slug: str                      # also the page of the region on bezsvitla.com.ua
    name_uk: str
    name_en: str
    queues: list
    sources: Tuple[str, ...]
    yasno: Optional[Tuple[int, int]] = None
    data_file: Optional[str] = None
    svitlobot: Optional[str] = None  # folder of the region in Svitlobot-official/timetables
    telegram: Optional[str] = None   # official Telegram channel with the schedule as text


BZ = "bezsvitla"
SB = "svitlobot"
TG = "telegram"

REGIONS = [
    Region("poltavska-oblast", "Полтавська область", "Poltava region", TWELVE, ("poe", "oe_data", SB, BZ), data_file="Poltavaoblenergo.json", svitlobot="poltava"),  # the file has the half hours of switching, as poe.pl.ua does
    Region("kharkivska-oblast", "Харківська область", "Kharkiv region", TWELVE, ("oe_data", SB, BZ), data_file="Kharkivoblenerho.json", svitlobot="kharkiv"),
    # ДнЕМ (DTEK Dnipro networks): 18 queues. Its YASNO feed has no X.2 queues, those belong to ЦЕК below.
    Region("dnipropetrovska-oblast", "Дніпропетровська область (ДнЕМ)", "Dnipropetrovsk region (DnEM)", DNEM_QUEUES,
           ("yasno", "dtek_data", SB), yasno=(3, 301), data_file="dnipro.json", svitlobot="dnipro_dtek"),
    # ЦЕК (the central electric networks of Dnipro): 12 queues, a separate scheme. Only YASNO has it. The page of
    # bezsvitla.com.ua mixes both Dnipro operators under the same queue names, so it is not a source for either.
    Region("dnipro-cek", "Дніпро (ЦЕК)", "Dnipro (CEK)", TWELVE, ("yasno", SB), yasno=(3, 303), svitlobot="dnipro_cek"),
    Region("odeska-oblast", "Одеська область", "Odesa region", TWELVE, ("dtek_data", SB, BZ), data_file="odesa.json", svitlobot="odesa"),
    Region("kyivska-oblast", "Київська область", "Kyiv region", TWELVE, ("dtek_data", SB, BZ), data_file="kyiv-region.json", svitlobot="kyiv_oblast"),
    Region("cherkaska-oblast", "Черкаська область", "Cherkasy region", TWELVE, ("oe_data", SB, BZ), data_file="Cherkasyoblenergo.json", svitlobot="cherkasy"),
    Region("chernihivska-oblast", "Чернігівська область", "Chernihiv region", TWELVE, ("oe_data", SB, BZ), data_file="Chernihivoblenergo.json", svitlobot="chernihiv"),
    Region("chernivetska-oblast", "Чернівецька область", "Chernivtsi region", CHERNIVTSI_QUEUES, (SB, BZ), svitlobot="chernivtsi"),
    Region("ivano-frankivska-oblast", "Івано-Франківська область", "Ivano-Frankivsk region", TWELVE, ("oe_data", SB, BZ), data_file="Prykarpattiaoblenerho.json", svitlobot="ivano_frankivsk"),
    Region("khmelnytska-oblast", "Хмельницька область", "Khmelnytskyi region", TWELVE, ("oe_data", SB, BZ), data_file="Khmelnytskoblenerho.json", svitlobot="khmelnytskyi"),
    Region("kirovohradska-oblast", "Кіровоградська область", "Kirovohrad region", TWELVE, (TG, SB, BZ), svitlobot="kirovohrad", telegram="SvitloKropyvnytskyiMisto"),
    Region("lvivska-oblast", "Львівська область", "Lviv region", TWELVE, ("oe_data", SB, BZ), data_file="Lvivoblenerho.json", svitlobot="lviv"),
    Region("mykolaivska-oblast", "Миколаївська область", "Mykolaiv region", TWELVE, (SB, BZ), svitlobot="mykolaiv"),
    Region("rivnenska-oblast", "Рівненська область", "Rivne region", TWELVE, ("oe_data", SB, BZ), data_file="Rivneoblenergo.json", svitlobot="rivne"),
    Region("sumska-oblast", "Сумська область", "Sumy region", TWELVE, (SB, BZ), svitlobot="sumy"),
    Region("ternopilska-oblast", "Тернопільська область", "Ternopil region", TERNOPIL_QUEUES, ("oe_data", SB, BZ), data_file="Ternopiloblenerho.json", svitlobot="ternopil"),
    Region("vinnytska-oblast", "Вінницька область", "Vinnytsia region", TWELVE, ("voe_data", SB, BZ), data_file="Vinnytsiaoblenerho.json", svitlobot="vinnytsia"),
    Region("volynska-oblast", "Волинська область", "Volyn region", TWELVE, (SB, BZ), svitlobot="volyn"),
    Region("zakarpatska-oblast", "Закарпатська область", "Zakarpattia region", TWELVE, ("oe_data", SB, BZ), data_file="Zakarpattiaoblenerho.json", svitlobot="zakarpattia"),
    Region("zaporizka-oblast", "Запорізька область", "Zaporizhzhia region", TWELVE, ("oe_data", SB, BZ), data_file="Zaporizhzhiaoblenergo.json", svitlobot="zaporizhzhia"),
    Region("zhytomyrska-oblast", "Житомирська область", "Zhytomyr region", TWELVE, ("oe_data", SB, BZ), data_file="Zhytomyroblenergo.json", svitlobot="zhytomyr"),
    Region("kyiv", "Київ", "Kyiv city", KYIV_QUEUES, ("yasno", "dtek_data", SB, BZ), yasno=(25, 902), data_file="kyiv.json", svitlobot="kyiv"),
]

# where each source lives
RAW_BASE = {
    "dtek_data": "https://raw.githubusercontent.com/Baskerville42/outage-data-ua/main/data/",
    "oe_data": "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/",
    "voe_data": "https://raw.githubusercontent.com/vn-progr/gpv-voe-vinnytsia/main/data/",
}
SOURCE_INFO = {
    "poe": ("poe.pl.ua", "https://www.poe.pl.ua/disconnection/power-outages/"),
    "yasno": ("yasno.ua", "https://yasno.ua/"),
    "dtek_data": ("outage-data-ua (GitHub)", "https://github.com/Baskerville42/outage-data-ua"),
    "oe_data": ("OE_OUTAGE_DATA (GitHub)", "https://github.com/yaroslav2901/OE_OUTAGE_DATA"),
    "voe_data": ("gpv-voe-vinnytsia (GitHub)", "https://github.com/vn-progr/gpv-voe-vinnytsia"),
    "svitlobot": ("Світлобот / Svitlobot (svitlobot.in.ua, CC BY 4.0)", "https://github.com/Svitlobot-official/timetables"),
    "telegram": ("Telegram of the operator", "https://t.me/"),
    "bezsvitla": ("bezsvitla.com.ua", "https://bezsvitla.com.ua/"),
}


# Sources that are switched off: the collector does not ask them at all (the parsers stay in the code and the chains
# stay as they are). bezsvitla.com.ua has refused the collector since 2026-12-20 (a browser check), so asking it only
# costs a request that fails. The environment variable COLLECTOR_DISABLED_SOURCES replaces this list: a list of source ids
# separated by commas ("bezsvitla,telegram"); set but empty it switches everything on, e.g. to try bezsvitla again.
DISABLED_SOURCES = frozenset({"bezsvitla"})
DISABLED_ENV = "COLLECTOR_DISABLED_SOURCES"


def disabled_sources() -> frozenset:
    raw = os.environ.get(DISABLED_ENV)
    if raw is None:
        return DISABLED_SOURCES
    ids = frozenset(x.strip() for x in raw.split(",") if x.strip())
    unknown = ids - set(SOURCE_INFO)
    if unknown:
        raise ValueError(f"{DISABLED_ENV}: unknown source(s) {sorted(unknown)}")
    return ids
