"""Tests for the BubbleGrid rules.  Run:  python -m unittest -v"""

import csv
import unittest

import generate_data
from classifier import classify_at, distance_km, load

GARGZDAI = (55.705, 21.420)


def setUpModule():
    global NIGHT
    if not (generate_data.OUT / "night.csv").exists():
        generate_data.main()
    NIGHT = load()


def at(hhmmss):
    return f"2026-11-03T{hhmmss}"


class TestData(unittest.TestCase):
    def test_jammed_anchor_checks_cannot_be_run(self):
        with open(generate_data.OUT / "anchor_night.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        jammed = [r for r in rows if r["status"] == "jammed"]
        spoofed = [r for r in rows if r["status"] == "spoofed"]
        self.assertTrue(jammed and spoofed)
        for r in jammed:
            self.assertEqual((r["osnma_ok"], r["clock_ok"], r["gps_galileo_agree"]),
                             ("-1", "-1", "-1"))
        for r in spoofed:
            self.assertEqual((r["osnma_ok"], r["gps_galileo_agree"]), ("0", "0"))


class TestGnssStatus(unittest.TestCase):
    def test_gnss_status_uses_avl69_values(self):
        with open(generate_data.OUT / "night.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertNotIn("gnss_fix", rows[0])
        self.assertEqual({r["gnss_status"] for r in rows}, {"1", "2"})
        # BF-12's device fault: GNSS ON without fix (2) from 02:10
        bf12 = {r["timestamp"][11:]: r["gnss_status"] for r in rows if r["truck_id"] == "BF-12"}
        self.assertEqual((bf12["02:09:30"], bf12["02:10:00"]), ("1", "2"))


class TestTheft(unittest.TestCase):
    def setUp(self):
        self.v, self.areas = classify_at(NIGHT, at("02:12:00"))

    def test_bf07_is_theft_not_regional(self):
        self.assertEqual(self.v["BF-07"]["status"], "theft")

    def test_bf01_passing_by_is_normal(self):
        self.assertEqual(self.v["BF-01"]["status"], "normal")

    def test_bubble_uses_only_parked_trucks(self):
        theft = [a for a in self.areas if a["kind"] == "theft"]
        self.assertEqual(len(theft), 1)
        self.assertEqual(theft[0]["trucks"], ["BF-07", "X-01", "X-02"])
        self.assertLessEqual(theft[0]["radius_m"], 150)

    def test_passing_truck_is_a_reason(self):
        self.assertTrue(any("passing truck" in r for r in self.v["BF-07"]["reasons"]),
                        self.v["BF-07"]["reasons"])

    def test_rest_stop_is_its_own_group(self):
        regional = [a for a in self.areas if a["kind"] == "regional"]
        self.assertEqual(len(regional), 1)
        self.assertNotIn("BF-07", regional[0]["trucks"])


class TestDriveAway(unittest.TestCase):
    def check(self, hhmmss):
        v, _ = classify_at(NIGHT, at(hhmmss))
        bf07 = v["BF-07"]
        self.assertEqual(bf07["status"], "theft")
        self.assertEqual(bf07["confidence"], "high")
        self.assertTrue(any("moving while invisible" in r for r in bf07["reasons"]),
                        bf07["reasons"])
        self.assertFalse(any(r.startswith("Parked") for r in bf07["reasons"]),
                         bf07["reasons"])

    def test_bf07_moving_invisible_0222(self):
        self.check("02:22:00")

    def test_bf07_moving_invisible_0225(self):
        self.check("02:25:00")


class TestNeverNormalWhenJammed(unittest.TestCase):
    def test_x06_is_regional_0206(self):
        v, _ = classify_at(NIGHT, at("02:06:00"))
        self.assertEqual(v["X-06"]["status"], "regional")

    def test_every_jammed_truck_has_a_verdict(self):
        """All night: jamming >= 1 is never plain normal (passers say why)."""
        times = sorted({r["t"] for rows in NIGHT["trucks"].values() for r in rows})
        for t in times:
            v, _ = classify_at(NIGHT, t)
            for tid, rows in NIGHT["trucks"].items():
                row = next(r for r in rows if r["t"] == t)
                if row["jamming"] >= 1 and v[tid]["status"] == "normal":
                    self.assertTrue(any("Drove past a jammer" in r for r in v[tid]["reasons"]),
                                    f"{tid} at {t:%H:%M:%S} is jammed but normal")


class TestRegional(unittest.TestCase):
    REGIONAL_TRUCKS = ("BF-02", "BF-04", "BF-05", "X-06", "X-07", "X-08",
                       "X-09", "X-10", "X-11")

    def test_moving_invisible_regional_trucks_stay_regional(self):
        """They drive with CAN speed and a frozen position, like BF-07,
        but the regional-group exception keeps them regional, never theft."""
        times = sorted({r["t"] for r in NIGHT["trucks"]["BF-02"]
                        if "02:05:00" <= r["t"].strftime("%H:%M:%S") < "02:20:00"})
        invisible_seen = 0
        for t in times:
            v, _ = classify_at(NIGHT, t)
            for tid in self.REGIONAL_TRUCKS:
                row = next(r for r in NIGHT["trucks"][tid] if r["t"] == t)
                if row["jamming"] >= 1:
                    self.assertEqual(v[tid]["status"], "regional", f"{tid} at {t:%H:%M:%S}")
                    if row["fix"] == 0 and row["speed"] > 0 and row["ignition"] == 1:
                        invisible_seen += 1
        self.assertGreater(invisible_seen, 50)  # the exception really was exercised

    def test_taurage_and_klaipeda_in_one_group_0210(self):
        _, areas = classify_at(NIGHT, at("02:10:00"))
        regional = [a for a in areas if a["kind"] == "regional"]
        self.assertEqual(len(regional), 1, [a["trucks"] for a in regional])
        members = regional[0]["trucks"]
        for tid in ("X-08", "BF-04", "X-11", "BF-05", "X-10"):  # Tauragė, Šilutė, Klaipėda
            self.assertIn(tid, members)

    def test_trucks_near_gargzdai_are_regional_not_spoofing(self):
        v, _ = classify_at(NIGHT, at("02:10:00"))
        near = [tid for tid, rows in NIGHT["trucks"].items()
                for r in rows if r["t"].strftime("%H:%M:%S") == "02:10:00"
                and distance_km(r["lat"], r["lon"], *GARGZDAI) <= 15]
        self.assertGreaterEqual(len(near), 2)
        for tid in near:
            self.assertEqual(v[tid]["status"], "regional", tid)


class TestSpoofing(unittest.TestCase):
    def setUp(self):
        self.v, _ = classify_at(NIGHT, at("02:20:00"))

    def test_x10_is_not_spoofing(self):
        self.assertNotEqual(self.v["X-10"]["status"], "spoofing")

    def test_bf03_is_spoofing(self):
        self.assertEqual(self.v["BF-03"]["status"], "spoofing")


class TestFault(unittest.TestCase):
    def test_bf12_is_fault(self):
        v, _ = classify_at(NIGHT, at("02:15:00"))
        self.assertEqual(v["BF-12"]["status"], "fault")


if __name__ == "__main__":
    unittest.main()
