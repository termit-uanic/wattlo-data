import json
import os
import unittest
from unittest import mock
from datetime import datetime, timezone

from collector import build, regions, sources

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
KIROVOHRAD = next(r for r in regions.REGIONS if r.slug == "kirovohradska-oblast")
NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def hours(*ranges):
    """The day with no power in the given hour ranges, e.g. hours((12, 14))."""
    flags = ["0"] * 48
    for a, b in ranges:
        for k in range(a * 2, b * 2):
            flags[k] = "1"
    return "".join(flags)


class Svitlobot(unittest.TestCase):
    def test_slots_become_half_hours(self):
        r = sources.parse_svitlobot_queue(fixture("svitlobot_kirovohrad_3_1.json"), NOW)
        self.assertEqual(r["2026-12-20"], hours((12, 14), (16, 18), (20, 22)))
        self.assertEqual(r["2026-12-19"], hours((8, 10)))

    def test_a_day_that_is_not_published_is_absent(self):
        r = sources.parse_svitlobot_queue(fixture("svitlobot_kirovohrad_3_1.json"), NOW)
        self.assertNotIn("2026-12-21", r)

    def test_half_hour_slots(self):
        doc = {"source_updated_at": "2026-12-20T07:42:29+02:00",
               "days": [{"date": "2026-12-20", "slots": [2, 3] + [0] * 22}]}
        r = sources.parse_svitlobot_queue(json.dumps(doc), NOW)
        self.assertEqual(r["2026-12-20"], "10" + "01" + "00" * 22)

    def test_a_file_the_source_has_not_updated_for_days_is_refused(self):
        doc = json.loads(fixture("svitlobot_kirovohrad_3_1.json"))
        doc["source_updated_at"] = "2026-12-10T07:42:29+02:00"
        with self.assertRaises(sources.SourceError):
            sources.parse_svitlobot_queue(json.dumps(doc), NOW)

    def test_fetch_asks_for_every_queue_and_leaves_out_the_missing_ones(self):
        asked = []

        def getter(url):
            asked.append(url)
            if url.endswith("/6.2.json"):
                raise sources.SourceError("404")
            return fixture("svitlobot_kirovohrad_3_1.json")
        out = sources.fetch("svitlobot", KIROVOHRAD, getter=getter, now=NOW)
        self.assertEqual(len(asked), 12)
        self.assertTrue(all("/kirovohrad/" in u for u in asked))
        self.assertEqual(len(out), 11)
        self.assertNotIn("6.2", out)

    def test_fetch_fails_when_nothing_answers(self):
        def getter(url):
            raise sources.SourceError("down")
        with self.assertRaises(sources.SourceError):
            sources.fetch("svitlobot", KIROVOHRAD, getter=getter, now=NOW)

    def test_every_region_has_a_folder_and_the_queues_the_mirror_has(self):
        for r in regions.REGIONS:
            self.assertTrue(r.svitlobot, r.slug)
            self.assertIn("svitlobot", r.sources, r.slug)


class Telegram(unittest.TestCase):
    def test_the_latest_post_of_a_day_wins(self):
        r = sources.parse_telegram(fixture("telegram_kirovohrad.html"), regions.TWELVE, NOW)
        self.assertEqual(sorted(r), sorted(regions.TWELVE))
        self.assertEqual(r["1.1"]["2026-12-20"], hours((16, 18)))
        self.assertEqual(r["3.1"]["2026-12-20"], hours((16, 18), (20, 22)))
        self.assertEqual(r["4.1"]["2026-12-20"], hours((18, 20), (22, 24)))

    def test_a_post_without_a_schedule_is_skipped(self):
        r = sources.parse_telegram(fixture("telegram_kirovohrad.html"), regions.TWELVE, NOW)
        self.assertEqual({d for days in r.values() for d in days}, {"2026-12-20"})

    def test_minutes_and_no_outages(self):
        page = ('<div data-post="c/1"><time datetime="2026-12-20T05:00:00+00:00"></time>'
                '<div class="tgme_widget_message_text js-message_text">На 21.12.2026 графік:<br/>'
                'Черга 1.1: 08:30-10:00<br/>Черга 1.2: відключень не передбачено</div></div>')
        r = sources.parse_telegram(page, ["1.1", "1.2"], NOW)
        self.assertEqual(r["1.1"]["2026-12-21"], "0" * 17 + "111" + "0" * 28)
        self.assertEqual(r["1.2"]["2026-12-21"], "0" * 48)

    def test_a_change_names_only_the_queues_with_outages(self):
        def post(n, hour, text):
            return (f'<div data-post="c/{n}"><time datetime="2026-12-20T{hour}:00:00+00:00"></time>'
                    f'<div class="tgme_widget_message_text js-message_text">{text}</div></div>')
        first = post(1, "05", "На 20.12.2026 графік:<br/>Черга 1.1: 10-12<br/>Черга 1.2: 14-16")
        change = post(2, "09", "На 20.12.2026 внесено зміни до графіка:<br/>Черга 1.2: 14-15")
        r = sources.parse_telegram(first + change, ["1.1", "1.2"], NOW)
        self.assertEqual(r["1.1"]["2026-12-20"], "0" * 48)
        self.assertEqual(r["1.2"]["2026-12-20"], hours((14, 15)))
        cancel = post(3, "10", "За розпорядженням 20.12.2026 застосування графіка погодинних відключень "
                               "(ГПВ) скасовано.")
        r = sources.parse_telegram(first + cancel, ["1.1", "1.2"], NOW)
        self.assertEqual({d["2026-12-20"] for d in r.values()}, {"0" * 48})

    def test_a_post_that_lists_a_few_queues_is_not_a_schedule(self):
        page = ('<div data-post="c/1"><time datetime="2026-12-20T05:00:00+00:00"></time>'
                '<div class="tgme_widget_message_text js-message_text">На 21.12.2026 уточнення:<br/>'
                'Черга 1.1: 08-10</div></div>')
        self.assertEqual(sources.parse_telegram(page, regions.TWELVE, NOW), {})

    def test_fetch_reads_the_channel_of_the_region(self):
        asked = []

        def getter(url):
            asked.append(url)
            return fixture("telegram_kirovohrad.html")
        out = sources.fetch("telegram", KIROVOHRAD, getter=getter, now=NOW)
        self.assertEqual(asked, ["https://t.me/s/SvitloKropyvnytskyiMisto"])
        self.assertIn("2026-12-20", out["2.2"])

    def test_a_region_without_a_channel_has_no_such_source(self):
        lviv = next(r for r in regions.REGIONS if r.slug == "lvivska-oblast")
        with self.assertRaises(sources.SourceError):
            sources.fetch("telegram", lviv, getter=lambda u: "", now=NOW)


class Chains(unittest.TestCase):
    def test_bezsvitla_is_the_last_resort_and_missing_where_it_mixes_operators(self):
        for r in regions.REGIONS:
            if "bezsvitla" in r.sources:
                self.assertEqual(r.sources[-1], "bezsvitla", r.slug)
        by = {r.slug: r for r in regions.REGIONS}
        self.assertNotIn("bezsvitla", by["dnipro-cek"].sources)
        self.assertNotIn("bezsvitla", by["dnipropetrovska-oblast"].sources)

    def test_every_source_of_every_region_has_what_it_needs(self):
        for r in regions.REGIONS:
            for s in r.sources:
                self.assertIn(s, regions.SOURCE_INFO, (r.slug, s))
                if s in regions.RAW_BASE:
                    self.assertTrue(r.data_file, (r.slug, s))
                if s == "telegram":
                    self.assertTrue(r.telegram, r.slug)
                if s == "yasno":
                    self.assertTrue(r.yasno, r.slug)

    def test_kirovohrad_reads_the_channel_first_and_falls_back_to_the_mirror(self):
        # the mirror lags behind the channel by hours (it only has the posts it has parsed), so the channel goes first
        self.assertEqual(KIROVOHRAD.sources, ("telegram", "svitlobot", "bezsvitla"))

        def fetcher(source, region, now=None):
            if source == "telegram":
                raise sources.SourceError("down")
            days = sources.parse_svitlobot_queue(fixture("svitlobot_kirovohrad_3_1.json"), now)
            return {q: days for q in region.queues}
        primary, result, report = build.collect_region(KIROVOHRAD, fetcher, NOW)
        self.assertEqual(primary, "svitlobot")
        self.assertEqual(report[0]["url"], "https://t.me/SvitloKropyvnytskyiMisto")
        self.assertFalse(report[0]["ok"])


class Switch(unittest.TestCase):
    def collect(self, env):
        asked = []

        def fetcher(source, region, now=None):
            asked.append(source)
            raise sources.SourceError("down")
        lviv = next(r for r in regions.REGIONS if r.slug == "lvivska-oblast")
        with mock.patch.dict(os.environ, env):
            _, _, report = build.collect_region(lviv, fetcher, NOW)
        return asked, report

    def test_bezsvitla_is_off_by_default_and_is_never_asked(self):
        os.environ.pop(regions.DISABLED_ENV, None)
        asked, report = self.collect({})
        self.assertNotIn("bezsvitla", asked)
        self.assertEqual(asked, ["oe_data", "svitlobot"])
        self.assertEqual([e["id"] for e in report], asked)

    def test_the_variable_replaces_the_list(self):
        asked, _ = self.collect({regions.DISABLED_ENV: "oe_data,telegram"})
        self.assertEqual(asked, ["svitlobot", "bezsvitla"])

    def test_an_empty_variable_switches_everything_on(self):
        asked, _ = self.collect({regions.DISABLED_ENV: ""})
        self.assertEqual(asked, ["oe_data", "svitlobot", "bezsvitla"])

    def test_an_unknown_id_is_an_error_not_a_silent_typo(self):
        with mock.patch.dict(os.environ, {regions.DISABLED_ENV: "bezvsitla"}):
            with self.assertRaises(ValueError):
                regions.disabled_sources()

    def test_all_sources_off_leaves_the_region_without_a_source(self):
        every = ",".join(regions.SOURCE_INFO)
        asked, report = self.collect({regions.DISABLED_ENV: every})
        self.assertEqual((asked, report), ([], []))


if __name__ == "__main__":
    unittest.main()
