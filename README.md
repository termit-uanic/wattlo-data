# wattlo-data

<div align="center">

### 🇺🇦 Glory to Ukraine! Glory to the heroes! / Слава Україні! Героям Слава! 🇺🇦

[![Stand With Ukraine](https://raw.githubusercontent.com/vshymanskyy/StandWithUkraine/main/banner2-direct.svg)](https://stand-with-ukraine.pp.ua)

</div>

---

The schedules of power outages in Ukraine for the [Wattlo](https://github.com/termit-uanic/wattlo) app (an Android phone
and Wear OS watch app), collected from public sources into one small JSON file per region.

* **What it is:** a collector (Python, no dependencies) that GitHub Actions runs every 7 minutes. It asks the sources of
  every region, picks the first usable one, compares it with the others, and writes `data/v1/regions/<region>.json`.
  The files are committed when a schedule changes, so the history of this repository is the history of the schedules.
* **What the app reads:** the same files with the time of the check, published to GitHub Pages
  (`https://wattlo.poltorak.family/v1/index.json`, `.../v1/regions/<region>.json`).
* **Not an official service.** The schedules come from the sources below and may differ from the actual outages;
  emergency outages are usually not in them at all.

## Format `v1`

`v1/index.json` lists the regions: `{"version": 1, "regions": [{"region", "name": {"uk", "en"}, "source", "updatedAt", "days"}]}`.

`v1/regions/<region>.json` (the name of the file is the slug of the region):

```json
{
 "version": 1,
 "region": "lvivska-oblast",
 "name": {"uk": "Львівська область", "en": "Lviv region"},
 "queues": ["1.1", "1.2", "..."],
 "source": "bezsvitla",
 "sources": [{"id": "bezsvitla", "name": "bezsvitla.com.ua", "url": "https://bezsvitla.com.ua/", "ok": true},
             {"id": "oe_data", "name": "OE_OUTAGE_DATA (GitHub)", "url": "...", "ok": true, "agreement": 1.0}],
 "days": {"2026-11-22": {"1.1": "000000...", "1.2": "..."}, "2026-11-23": {"...": "..."}},
 "updatedAt": "2026-11-22T15:59:18Z",
 "checkedAt": "2026-11-22T16:05:02Z",
 "attribution": "..."
}
```

* `queues`: the queues (groups) of the region; Kyiv has 60 sub-queues (`1.1` … `60.1`), Ternopil region 14, Chernivtsi
  region 12 groups (`1` … `12`), the others 12 (`1.1` … `6.2`).
* `days`: a day (the date in Kyiv) holds the state of every queue as 48 characters, one per half hour from 00:00:
  `0` power on, `1` off, `2` may be off (the half hour of switching). Only the days the source has published are there
  (today, and tomorrow once it is published).
* `source`: the source the data is from (`null` when none works: the old file is kept); `sources`: every source that was
  tried, whether it answered, and `agreement`: the part of the queues whose schedule of today is the same as in the chosen
  source (the half hours marked `2` are not compared).
* `updatedAt`: when the schedule last changed. `checkedAt` (only in the published files): when the collector last looked,
  a file whose `checkedAt` is old means the collector has stopped.

## Sources

In the order they are tried (see `collector/regions.py`; the first one that has a schedule of today for most queues wins):

* [YASNO](https://yasno.ua/) (`app.yasno.ua`, the planned-outages JSON): Kyiv, Dnipropetrovsk region (operator DnEM).
* [Baskerville42/outage-data-ua](https://github.com/Baskerville42/outage-data-ua): the JSON of DTEK (Kyiv, Kyiv region,
  Dnipropetrovsk region, Odesa region).
* [yaroslav2901/OE_OUTAGE_DATA](https://github.com/yaroslav2901/OE_OUTAGE_DATA) and
  [vn-progr/gpv-voe-vinnytsia](https://github.com/vn-progr/gpv-voe-vinnytsia): the JSON of the regional power companies,
  collected by volunteers. They can lag behind the sites by hours.
* The public preview of the official Telegram channel of the operator (`t.me/s/<channel>`), when it posts the schedule
  as text ("Черга 1.1: 12-14, 16-18"): Kirovohrad region (`SvitloKropyvnytskyiMisto`), where it goes first. Other
  operators post pictures or free text, so only the channels that were checked are used.
* [Svitlobot timetables](https://github.com/Svitlobot-official/timetables) (CC BY 4.0, [Світлобот](https://svitlobot.in.ua)):
  a JSON per queue for every region. It is a mirror of the sources above (and of the channels), so it can lag and is
  tried after the first-hand ones; it is the only source of some regions (Mykolaiv, Sumy, Volyn, Chernivtsi).
* [bezsvitla.com.ua](https://bezsvitla.com.ua/): the page of every region (its terms allow using the materials with an
  active link to it, which is what `sources` is for). Since 2026-12-20 the site asks for a browser check and answers
  the collector with 403, so it is the last resort of every chain and **is switched off** (its parser is kept).

Any source can be switched off without touching the chains: `DISABLED_SOURCES` in `collector/regions.py` (now
`bezsvitla`), or the environment variable `COLLECTOR_DISABLED_SOURCES` with ids separated by commas, which replaces that
list (`COLLECTOR_DISABLED_SOURCES=` empty switches everything on, `COLLECTOR_DISABLED_SOURCES=bezsvitla,telegram` turns
off two). A switched-off source is not asked and does not appear in `sources` of the files. In a GitHub Actions workflow
it is an `env:` entry of the collector step; an unknown id stops the run, so a typo is not silent.
* poe.pl.ua, the official schedule of Poltava region, goes first there. It does not answer to requests from outside Ukraine
  (the GitHub runners are in the USA), so the collector asks it through a Ukrainian proxy, which is set by the secrets
  `POE_PROXY_USER` and `POE_PROXY_PASSWORD` of the repository. Without them, or when the proxy fails, the next source of the
  region is used, as for any other source.

The hours of the volunteers' files (`yes`, `no`, `first`, `second`, `maybe`, `mfirst`, `msecond`) were checked against
poe.pl.ua on all queues of Poltava region: `msecond` is off in the first half of the hour and "may be off" in the second,
`mfirst` the other way round.

## Run and test

```bash
python -m collector data/v1 --site _site/v1     # exit code 1: see below
python -m unittest discover -s tests -t .
```

A run fails when a region has no schedule of today **and none of its sources answers**: something is broken. When a source
answers but has nothing fresh (the operator has not published the day, a mirror is behind, too few queues), the run only
gets a warning (`::warning::` in the log of GitHub Actions), and the file of the region keeps what it had.

MIT, see [LICENSE](LICENSE).
