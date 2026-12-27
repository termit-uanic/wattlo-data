import os
import unittest
from datetime import date, datetime, timezone

from collector import regions, sources

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class Bezsvitla(unittest.TestCase):
    def test_kyiv_sub_queue(self):
        r = sources.parse_bezsvitla(fixture("bezsvitla_kyiv.html"), regions.KYIV_QUEUES, date(2026, 11, 20))
        self.assertEqual(sorted(r), ["1.1", "10.1", "11.1"])
        # the card has no schedule for tomorrow yet
        self.assertEqual(list(r["10.1"]), ["2026-11-20"])
        self.assertEqual(r["10.1"]["2026-11-20"], "0" * 22 + "1" * 10 + "0" * 10 + "1" * 6)

    def test_queue_1_1_is_not_11_1(self):
        r = sources.parse_bezsvitla(fixture("bezsvitla_kyiv.html"), regions.KYIV_QUEUES, date(2026, 11, 20))
        self.assertNotEqual(r["1.1"]["2026-11-20"], r["11.1"]["2026-11-20"])
        self.assertEqual(r["1.1"]["2026-11-20"][9:15], "111111")  # no power 04:30-07:30

    def test_ternopil_odd_queues(self):
        r = sources.parse_bezsvitla(fixture("bezsvitla_ternopil.html"), regions.TERNOPIL_QUEUES, date(2026, 11, 21))
        for q in ("1.1", "7.2", "12.2"):
            self.assertEqual(r[q]["2026-11-21"], "0" * 48, q)

    def test_chernivtsi_groups(self):
        r = sources.parse_bezsvitla(fixture("bezsvitla_chernivtsi.html"), regions.CHERNIVTSI_QUEUES, date(2026, 11, 21))
        self.assertEqual(r["1"]["2026-11-21"], "0" * 48)
        self.assertEqual(r["5"]["2026-11-21"], "1" + "0" * 47)
        self.assertEqual(r["9"]["2026-11-21"], "0" + "1" * 4 + "0" * 43)
        self.assertEqual(r["12"]["2026-11-21"], "11" + "0" * 46)  # "Група 12" is not "Група 1"
        self.assertNotIn("2", r)

    def test_a_queue_that_is_not_there_is_absent(self):
        r = sources.parse_bezsvitla(fixture("bezsvitla_kyiv.html"), ["2.1"], date(2026, 11, 20))
        self.assertEqual(r, {})


class Yasno(unittest.TestCase):
    def test_today_from_slots(self):
        r = sources.parse_yasno(fixture("yasno_kyiv.json"), regions.KYIV_QUEUES)
        # off 01:00-05:00, 11:30-15:30 and 22:00-24:00
        expected = "00" + "1" * 8 + "0" * 13 + "1" * 8 + "0" * 13 + "1" * 4
        self.assertEqual(r["1.1"], {"2026-11-21": expected})

    def test_no_outages_and_the_days_without_a_schedule(self):
        text = """{"3.1": {"today": {"slots": [], "date": "2026-11-21T00:00:00+02:00", "status": "NoOutages"},
            "tomorrow": {"slots": [], "date": "2026-11-22T00:00:00+02:00", "status": "EmergencyShutdowns"}}}"""
        r = sources.parse_yasno(text, ["3.1", "4.1"])
        self.assertEqual(r, {"3.1": {"2026-11-21": "0" * 48}})

    def test_dnipro_operators_have_their_own_queues(self):
        # DnEM (operator 301) has 18 queues X.1, CEK (303) has 12: the queue lists of the regions must match them
        dnem = sources.parse_yasno(fixture("yasno_dnem.json"), regions.DNEM_QUEUES)
        cek = sources.parse_yasno(fixture("yasno_cek.json"), regions.TWELVE)
        self.assertEqual(sorted(dnem), sorted(regions.DNEM_QUEUES))
        self.assertEqual(sorted(cek), sorted(regions.TWELVE))
        for rows in (dnem, cek):
            for days in rows.values():
                self.assertTrue(all(len(v) == sources.SLOTS for v in days.values()))
        # the same queue name, a different schedule in each operator
        self.assertNotEqual(dnem["3.1"], cek["3.1"])
        by = {r.slug: r for r in regions.REGIONS}
        self.assertEqual(by["dnipropetrovska-oblast"].yasno, (3, 301))
        self.assertEqual(by["dnipro-cek"].yasno, (3, 303))
        self.assertEqual(by["dnipro-cek"].sources[0], "yasno")
        self.assertNotIn("bezsvitla", by["dnipro-cek"].sources)  # it mixes both operators


class Mirror(unittest.TestCase):
    now = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)

    def test_hours_and_halves(self):
        r = sources.parse_mirror(fixture("mirror_poltava.json"), ["1.1", "2.1"], self.now)
        s = r["1.1"]["2026-11-21"]
        self.assertEqual(len(s), 48)
        self.assertEqual(s[30:36], "111111")      # 15:00-18:00 no
        self.assertEqual(s[36:38], "20")          # 18:00-19:00 mfirst: may be off, then on
        self.assertEqual(s[42:46], "1111")        # 21:00-23:00 no
        self.assertEqual(s[46:48], "12")          # 23:00-24:00 msecond: off, then may be off
        self.assertEqual(s[:30], "0" * 30)

    def test_the_day_is_the_one_in_kyiv(self):
        # the key 1795212000 is 22:00 UTC on 20 November: the midnight of the 21st in Kyiv
        self.assertEqual(list(sources.parse_mirror(fixture("mirror_poltava.json"), ["1.1"], self.now)["1.1"]), ["2026-11-21"])

    def test_a_very_old_file_is_refused(self):
        with self.assertRaises(sources.SourceError):
            sources.parse_mirror(fixture("mirror_poltava.json"), ["1.1"], datetime(2026, 11, 24, 10, tzinfo=timezone.utc))

    def test_a_file_without_today_is_refused(self):
        with self.assertRaises(sources.SourceError):
            sources.parse_mirror(fixture("mirror_poltava.json"), ["1.1"], datetime(2026, 11, 22, 10, tzinfo=timezone.utc))

    def test_last_updated_as_a_number(self):
        text = '{"lastUpdated": 1795257108, "fact": {"data": {"1795212000": {"GPV1.1": {"1": "first", "2": "second"}}}}}'
        r = sources.parse_mirror(text, ["1.1"], datetime.fromtimestamp(1795257108 + 60, timezone.utc))
        self.assertEqual(r["1.1"]["2026-11-21"][:4], "1001")

    def test_an_unknown_queue_is_absent(self):
        self.assertEqual(sources.parse_mirror(fixture("mirror_poltava.json"), ["9.9"], self.now), {})


class Regions(unittest.TestCase):
    def test_the_table(self):
        self.assertEqual(len(regions.REGIONS), 23)
        self.assertEqual(len({r.slug for r in regions.REGIONS}), 23)
        for r in regions.REGIONS:
            if r.slug not in ("dnipro-cek", "dnipropetrovska-oblast"):  # bezsvitla mixes the two Dnipro operators
                self.assertIn("bezsvitla", r.sources, r.slug)  # every other region has its page there
            if "yasno" in r.sources:
                self.assertIsNotNone(r.yasno, r.slug)
            if any(s in regions.RAW_BASE for s in r.sources):
                self.assertIsNotNone(r.data_file, r.slug)
        self.assertEqual(len(regions.KYIV_QUEUES), 60)
        self.assertEqual(len(regions.TERNOPIL_QUEUES), 14)


if __name__ == "__main__":
    unittest.main()


class Poe(unittest.TestCase):
    def test_the_table_of_all_queues(self):
        r = sources.parse_poe(fixture("poe_gpv.html"), regions.TWELVE)
        self.assertEqual(sorted(r), sorted(regions.TWELVE))
        for day in r.values():
            self.assertEqual(len(day), 48)
            self.assertLessEqual(set(day), {"0", "1", "2"})
        # the cells of the first row in the file, read independently of the parser
        page = fixture("poe_gpv.html")
        row = page[page.index(">1.1</td>"):]
        row = row[:row.index("</tr>")]
        import re
        cells = re.findall(r"gpv-c gpv-s(\d)", row)
        self.assertEqual(r["1.1"], "".join({"1": "0", "2": "1", "3": "2"}[c] for c in cells))

    def test_a_day_that_is_not_published_is_empty(self):
        self.assertEqual(sources.parse_poe("<div>немає даних</div>", regions.TWELVE), {})

    def test_queues_of_other_regions_are_ignored(self):
        self.assertEqual(sources.parse_poe(fixture("poe_gpv.html"), ["1.1"]).keys(), {"1.1"})

    def test_fetch_asks_today_and_tomorrow(self):
        asked = []
        def poster(url, body):
            asked.append(body)
            return fixture("poe_gpv.html") if len(asked) == 1 else "<div></div>"
        region = next(r for r in regions.REGIONS if r.slug == "poltavska-oblast")
        now = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
        out = sources.fetch("poe", region, now=now, poster=poster)
        self.assertEqual(list(out["1.1"]), ["2026-12-11"])  # tomorrow is not published yet
        self.assertIn("11-12-2026", __import__("urllib.parse").parse.unquote(asked[0]))
        self.assertIn("12-12-2026", __import__("urllib.parse").parse.unquote(asked[1]))

    def test_the_table_of_tomorrow_is_not_taken_for_a_today_without_outages(self):
        table = fixture("poe_gpv.html")
        today = ('<div class="gpvinfodetail"> На <b>27 грудня 2026 року</b> застосування графіка погодинного '
                 'відключення електроенергії у Полтавській області не прогнозується.</div>')
        tomorrow = '<div class="gpvinfodetail"> <b>28 грудня 2026 року</b> застосовується ГПВ.' + table + "</div>"
        day, next_day = date(2026, 12, 27), date(2026, 12, 28)
        r = sources.parse_poe_day(today + tomorrow, regions.TWELVE, day)
        self.assertEqual(r, {q: "0" * 48 for q in regions.TWELVE})
        self.assertEqual(sources.parse_poe_day(tomorrow, regions.TWELVE, next_day),
                         sources.parse_poe(table, regions.TWELVE))
        self.assertEqual(sources.parse_poe_day(tomorrow, regions.TWELVE, day), {})

    def test_a_failed_today_is_an_error_a_failed_tomorrow_is_not(self):
        region = next(r for r in regions.REGIONS if r.slug == "poltavska-oblast")
        now = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
        def down(url, body):
            raise sources.SourceError("proxy request failed: URLError")
        with self.assertRaises(sources.SourceError):
            sources.fetch("poe", region, now=now, poster=down)
        calls = []
        def second_fails(url, body):
            calls.append(1)
            if len(calls) == 2:
                raise sources.SourceError("x")
            return fixture("poe_gpv.html")
        self.assertIn("1.1", sources.fetch("poe", region, now=now, poster=second_fails))

    def test_without_a_proxy_the_source_is_not_available(self):
        import os
        old = {k: os.environ.pop(k, None) for k in ("POE_PROXY_USER", "POE_PROXY_PASSWORD")}
        try:
            with self.assertRaises(sources.SourceError):
                sources.http_post_poe(sources.POE_URL, "x=1")
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v

    def test_poltava_falls_back_when_poe_does_not_answer(self):
        from collector import build
        region = next(r for r in regions.REGIONS if r.slug == "poltavska-oblast")
        self.assertEqual(region.sources[0], "poe")
        today = "2026-12-11"
        def fetcher(source, region, now=None):
            if source == "poe":
                raise sources.SourceError("no proxy configured")
            return {q: {today: "0" * 48} for q in region.queues}
        primary, result, report = build.collect_region(region, fetcher, datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc))
        self.assertEqual(primary, "oe_data")
        self.assertFalse(report[0]["ok"])
