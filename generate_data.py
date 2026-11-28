"""Generate the SIMULATED night replay for the BubbleGrid demo.

Writes three CSV files to data/:
  anchors.csv        fixed roadside Galileo OSNMA reference receivers
  night.csv          one row per truck every 30 s, 02:00-02:30
  anchor_night.csv   one row per anchor every 30 s
                     (osnma_ok / clock_ok / gps_galileo_agree:
                      1 = passed, 0 = failed, -1 = cannot be checked)

Truck fields mimic Teltonika trackers:
  gnss_fix  like AVL 69  (0 = no fix, 1 = fix)
  jamming   like AVL 318 (0 = none, 1 = noise detected, 2 = jammed)
When a tracker has no fix it repeats its last known position with speed 0,
as real trackers do.

Run:  python generate_data.py
"""

import csv
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

SEED = 42
OUT = Path(__file__).parent / "data"

NIGHT_START = datetime(2026, 11, 3, 2, 0, 0)
NIGHT_END = datetime(2026, 11, 3, 2, 30, 0)
STEP = timedelta(seconds=30)


def at(hh, mm):
    return datetime(2026, 11, 3, hh, mm, 0)


# --- Geography -------------------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2):
    """Great-circle distance (haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def offset(lat, lon, metres, bearing_deg):
    """Move a point by `metres` in direction `bearing_deg` (small distances)."""
    b = math.radians(bearing_deg)
    dlat = metres * math.cos(b) / 111_320
    dlon = metres * math.sin(b) / (111_320 * math.cos(math.radians(lat)))
    return lat + dlat, lon + dlon


# Highways as rough polylines of real waypoints (lat, lon).
ROUTES = {
    "A1": [  # Klaipėda - Kaunas - Vilnius
        (55.700, 21.170),  # 0 Klaipėda
        (55.690, 21.300),  # 1
        (55.705, 21.420),  # 2 Gargždai
        (55.660, 21.750),  # 3
        (55.600, 22.200),  # 4
        (55.530, 22.900),  # 5 Kryžkalnis
        (55.380, 23.150),  # 6 Raseiniai
        (55.150, 23.550),  # 7
        (54.950, 23.850),  # 8 Kaunas west
        (54.900, 23.980),  # 9
        (54.872, 24.060),  # 10 Kaunas rest stop
        (54.860, 24.400),  # 11 Kaišiadorys
        (54.780, 24.800),  # 12 Vievis
        (54.700, 25.100),  # 13
        (54.690, 25.220),  # 14 Vilnius
    ],
    "VIA_BALTICA": [  # Polish border - Marijampolė - Kaunas - Panevėžys - Latvia
        (54.410, 23.220),  # 0 near Kalvarija
        (54.560, 23.350),  # 1 Marijampolė
        (54.800, 23.700),  # 2
        (54.920, 23.950),  # 3 Kaunas
        (55.100, 24.100),  # 4
        (55.300, 24.050),  # 5 Kėdainiai area
        (55.550, 24.250),  # 6
        (55.730, 24.360),  # 7 Panevėžys
        (56.060, 24.400),  # 8 Pasvalys
        (56.390, 24.150),  # 9 Latvian border
    ],
    "A12": [  # Šiauliai - Kryžkalnis - Tauragė - Kaliningrad border
        (55.930, 23.310),  # 0 Šiauliai
        (55.700, 23.000),  # 1
        (55.530, 22.900),  # 2 Kryžkalnis
        (55.400, 22.600),  # 3
        (55.250, 22.290),  # 4 Tauragė
        (55.130, 21.920),  # 5 Pagėgiai
        (55.085, 21.900),  # 6 border
    ],
    "A9": [  # Šiauliai - Panevėžys
        (55.930, 23.310),
        (55.850, 23.800),
        (55.730, 24.360),
    ],
    "KLAIPEDA_SILUTE": [
        (55.700, 21.180),  # 0 Klaipėda
        (55.550, 21.300),  # 1
        (55.350, 21.480),  # 2 Šilutė
    ],
}

ANCHORS = [
    ("A01", "Klaipėda port", 55.700, 21.135),
    ("A02", "Klaipėda–Gargždai (A1)", 55.685, 21.400),
    ("A03", "Kryžkalnis (A1/A12)", 55.530, 22.905),
    ("A04", "Kaunas west (A1)", 54.950, 23.800),
    ("A05", "Kaunas east (A1)", 54.885, 24.085),
    ("A06", "Vilnius west (A1)", 54.720, 25.050),
    ("A07", "Marijampolė (Via Baltica)", 54.560, 23.350),
    ("A08", "Panevėžys (Via Baltica)", 55.730, 24.330),
    ("A09", "Šiauliai (A9/A12)", 55.920, 23.330),
]


# --- Events ----------------------------------------------------------------

# 1. Regional interference, south-west Lithuania (coast / Kaliningrad border).
#    Loosely based on real interference over Lithuania on 3 Nov 2026, but
#    smaller than aviation maps: ground receivers see a smaller area.
REGIONAL = dict(lat=55.35, lon=21.85, radius_km=50, edge_km=6,
                start=at(2, 5), end=at(2, 20), anchor="A02")

# 2. Thief's jammer at the Kaunas rest stop (point source, ~150 m bubble).
JAMMER = dict(lat=54.8725, lon=24.0610, jam_m=200, noise_m=400,
              start=at(2, 8), end=NIGHT_END + STEP)

# 2b. From 02:20 the thieves drive BF-07 away along A1 towards Vilnius.
#     It stays jammed with no fix, so its reported position stays frozen at
#     the rest stop: the truck moves while invisible. Ignition and speed come
#     from the vehicle (CAN bus), not from GNSS, so they still show it moving.
DRIVE_AWAY = dict(truck="BF-07", start=at(2, 20), speed_kmh=40,
                  route="A1", start_waypoint=10)

# 3. Device fault: BF-12 near Vilnius loses fix without any jamming flag.
FAULT = dict(truck="BF-12", start=at(2, 10))

# 4. Spoofing around Klaipėda port: no jamming flag, positions jump.
SPOOF = dict(lat=55.700, lon=21.135, radius_km=6,
             start=at(2, 15), end=at(2, 25), anchor="A01")


def active(event, t):
    return event["start"] <= t < event["end"]


# --- Trucks ----------------------------------------------------------------

REST_STOP_KAUNAS = [(54.8728, 24.0612), (54.8724, 24.0622), (54.8733, 24.0605)]
PORT_KLAIPEDA = [(55.7050, 21.1300), (55.6990, 21.1270), (55.7080, 21.1350),
                 (55.6960, 21.1330)]

# (truck_id, plan). Plans:
#   ("park", lat, lon)
#   ("drive", route, start_waypoint, direction (+1/-1), speed_kmh or None)
BALTIC_FREIGHT = [
    ("BF-01", ("drive", "A1", 8, +1, 82)),
    ("BF-02", ("drive", "A1", 2, +1, 80)),            # into regional zone
    ("BF-03", ("park", *PORT_KLAIPEDA[0])),            # spoofing at port
    ("BF-04", ("drive", "A12", 3, +1, 78)),           # Tauragė, regional
    ("BF-05", ("drive", "KLAIPEDA_SILUTE", 0, +1, 76)),  # regional
    ("BF-06", ("drive", "VIA_BALTICA", 1, +1, 84)),
    ("BF-07", ("park", *REST_STOP_KAUNAS[0])),         # theft
    ("BF-08", ("drive", "A1", 14, -1, 80)),
    ("BF-09", ("park", 55.7020, 24.3310)),             # Panevėžys rest stop
    ("BF-10", ("drive", "A9", 0, +1, 80)),
    ("BF-11", ("drive", "VIA_BALTICA", 7, +1, 82)),
    ("BF-12", ("drive", "A1", 12, +1, 62)),           # fault near Vilnius
    ("BF-13", ("drive", "A12", 0, +1, 76)),
    ("BF-14", ("drive", "A1", 5, +1, 84)),
    ("BF-15", ("park", 54.5450, 23.3600)),             # Marijampolė truck stop
]

OTHER_FLEETS = [
    ("X-01", ("park", *REST_STOP_KAUNAS[1])),          # theft
    ("X-02", ("park", *REST_STOP_KAUNAS[2])),          # theft
    ("X-03", ("park", *PORT_KLAIPEDA[1])),             # spoofing
    ("X-04", ("park", *PORT_KLAIPEDA[2])),             # spoofing
    ("X-05", ("park", *PORT_KLAIPEDA[3])),             # spoofing
    ("X-06", ("drive", "A1", 4, -1, None)),           # regional
    ("X-07", ("drive", "A12", 6, -1, 74)),            # regional
    ("X-08", ("park", 55.2550, 22.2850)),              # Tauragė, regional
    ("X-09", ("drive", "KLAIPEDA_SILUTE", 2, -1, 75)),  # regional
    ("X-10", ("drive", "A1", 0, +1, None)),           # regional
    ("X-11", ("park", 55.3450, 21.4750)),              # Šilutė, regional
    ("X-12", ("drive", "A1", 14, -1, None)),          # near BF-12
    ("X-13", ("drive", "A1", 12, +1, 70)),            # near BF-12
    ("X-14", ("park", 54.7050, 25.0900)),              # near BF-12
    ("X-15", ("drive", "A1", 5, +1, None)),
    ("X-16", ("drive", "A1", 8, -1, None)),
    ("X-17", ("drive", "VIA_BALTICA", 0, +1, None)),
    ("X-18", ("drive", "VIA_BALTICA", 4, -1, None)),
    ("X-19", ("drive", "VIA_BALTICA", 5, +1, None)),
    ("X-20", ("drive", "VIA_BALTICA", 9, -1, None)),
    ("X-21", ("drive", "A9", 2, -1, None)),
    ("X-22", ("drive", "A12", 0, +1, None)),
    ("X-23", ("drive", "A1", 10, +1, None)),
    ("X-24", ("drive", "A1", 11, -1, 80)),            # passes the jammer ~02:20
    ("X-25", ("park", 55.7030, 24.3330)),
    ("X-26", ("park", 54.9480, 23.8050)),
    ("X-27", ("drive", "A1", 8, +1, 78)),             # passes the jammer ~02:12
    ("X-28", ("drive", "VIA_BALTICA", 2, +1, None)),
    ("X-29", ("drive", "A9", 0, +1, None)),
    ("X-30", ("park", 55.5320, 22.9100)),              # Kryžkalnis truck stop
]


def route_points(route, direction):
    pts = ROUTES[route]
    return pts if direction > 0 else list(reversed(pts))


def point_along(pts, km):
    """Position `km` along a polyline; stays at the end if it runs out."""
    for (la1, lo1), (la2, lo2) in zip(pts, pts[1:]):
        seg = distance_km(la1, lo1, la2, lo2)
        if km <= seg:
            f = km / seg
            return la1 + f * (la2 - la1), lo1 + f * (lo2 - lo1), True
        km -= seg
    return pts[-1][0], pts[-1][1], False


def true_position(plan, start_km, speed, t):
    """Where the truck really is at time t, and whether it is moving."""
    if plan[0] == "park":
        return plan[1], plan[2], 0.0
    _, route, wp, direction, _ = plan
    pts = route_points(route, direction)
    hours = (t - NIGHT_START).total_seconds() / 3600
    lat, lon, moving = point_along(pts, start_km + speed * hours)
    return lat, lon, (speed if moving else 0.0)


def start_km_of(plan):
    if plan[0] == "park":
        return 0.0
    _, route, wp, direction, _ = plan
    pts = route_points(route, direction)
    idx = wp if direction > 0 else len(pts) - 1 - wp
    return sum(distance_km(*a, *b) for a, b in zip(pts[:idx], pts[1:idx + 1]))


# --- Simulation --------------------------------------------------------------

def timestamps():
    t = NIGHT_START
    while t <= NIGHT_END:
        yield t
        t += STEP


def simulate_trucks(rng):
    trucks = [(tid, "Baltic Freight", plan) for tid, plan in BALTIC_FREIGHT]
    trucks += [(tid, "other", plan) for tid, plan in OTHER_FLEETS]

    rows = []
    affected = {"regional": set(), "theft": set(), "fault": set(), "spoofing": set()}

    for tid, fleet, plan in trucks:
        speed = 0.0
        if plan[0] == "drive":
            speed = plan[4] or rng.uniform(72, 88)
        start_km = start_km_of(plan)
        last_fix = None  # (lat, lon) of last good fix

        for t in timestamps():
            lat, lon, v = true_position(plan, start_km, speed, t)
            ignition = 1 if plan[0] == "drive" else 0
            jamming, fix = 0, 1
            in_regional = False
            driven_away =tid == DRIVE_AWAY["truck"] and t >= DRIVE_AWAY["start"]
            if driven_away:
                away_plan = ("drive", DRIVE_AWAY["route"], DRIVE_AWAY["start_waypoint"], +1, None)
                hours = (t - DRIVE_AWAY["start"]).total_seconds() / 3600
                pts = route_points(DRIVE_AWAY["route"], +1)
                lat, lon, _ = point_along(pts, start_km_of(away_plan)
                                          + DRIVE_AWAY["speed_kmh"] * hours)
                v, ignition = DRIVE_AWAY["speed_kmh"], 1

            # 1. Regional interference
            if active(REGIONAL, t):
                d = distance_km(lat, lon, REGIONAL["lat"], REGIONAL["lon"])
                if d <= REGIONAL["radius_km"]:
                    jamming = 2
                    fix = 0 if rng.random() < 0.9 else 1
                    in_regional = True
                    affected["regional"].add(tid)
                elif d <= REGIONAL["radius_km"] + REGIONAL["edge_km"]:
                    jamming = max(jamming, 1)

            # 2. Local jammer (affects whoever is close, including passers-by)
            if active(JAMMER, t):
                d_m = distance_km(lat, lon, JAMMER["lat"], JAMMER["lon"]) * 1000
                if d_m <= JAMMER["jam_m"]:
                    jamming, fix = 2, 0
                    affected["theft"].add(tid)
                elif d_m <= JAMMER["noise_m"]:
                    jamming = max(jamming, 1)

            # The jammer travels with the stolen truck.
            if driven_away:
                jamming, fix = 2, 0

            # 3. Device fault
            if tid == FAULT["truck"] and t >= FAULT["start"]:
                fix = 0
                affected["fault"].add(tid)

            # 4. Spoofing: fix looks fine, no jamming flag, but position jumps
            spoofed = (active(SPOOF, t) and
                       distance_km(lat, lon, SPOOF["lat"], SPOOF["lon"]) <= SPOOF["radius_km"])
            if spoofed:
                affected["spoofing"].add(tid)

            # What the tracker reports
            if fix:
                rep_lat, rep_lon, rep_speed = lat, lon, v
                if spoofed:
                    rep_lat, rep_lon = offset(lat, lon, rng.uniform(120, 450), rng.uniform(0, 360))
                last_fix = (rep_lat, rep_lon)
            else:
                rep_lat, rep_lon = last_fix if last_fix else (lat, lon)
                # Speed comes from the vehicle CAN bus, so jammed trucks still
                # report it (BF-07 being driven away, trucks in regional
                # interference). The device-fault tracker reports 0.
                rep_speed = v if (driven_away or in_regional) else 0.0

            rows.append({
                "timestamp": t.isoformat(),
                "truck_id": tid,
                "fleet": fleet,
                "lat": round(rep_lat, 6),
                "lon": round(rep_lon, 6),
                "speed_kmh": round(rep_speed),
                "ignition": ignition,
                "gnss_fix": fix,
                "jamming": jamming,
                "gsm_online": 1,
            })
    return rows, affected


def simulate_anchors(rng):
    rows = []
    for anchor_id, _, _, _ in ANCHORS:
        for t in timestamps():
            status, noise = "clean", rng.uniform(8, 14)
            osnma_ok = clock_ok = agree = 1

            if anchor_id == REGIONAL["anchor"] and active(REGIONAL, t):
                # Jammed: no usable signal, so the checks cannot be run at all.
                # -1 means "cannot be checked" (not "failed").
                status, noise = "jammed", rng.uniform(72, 90)
                osnma_ok = clock_ok = agree = -1
            elif anchor_id == SPOOF["anchor"] and active(SPOOF, t):
                # Spoofed: signal looks normal, but Galileo signatures fail,
                # GPS and Galileo disagree and the clock jumps.
                status, noise = "spoofed", rng.uniform(15, 22)
                osnma_ok, clock_ok, agree = 0, 0, 0

            rows.append({
                "timestamp": t.isoformat(),
                "anchor_id": anchor_id,
                "status": status,
                "noise_level": round(noise, 1),
                "osnma_ok": osnma_ok,
                "clock_ok": clock_ok,
                "gps_galileo_agree": agree,
            })
    return rows


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Lithuanian place names on Windows
    rng = random.Random(SEED)
    OUT.mkdir(exist_ok=True)

    anchors = [{"anchor_id": a, "name": n, "lat": la, "lon": lo} for a, n, la, lo in ANCHORS]
    write_csv(OUT / "anchors.csv", anchors, ["anchor_id", "name", "lat", "lon"])

    trucks, affected = simulate_trucks(rng)
    write_csv(OUT / "night.csv", trucks, list(trucks[0].keys()))

    anchor_rows = simulate_anchors(rng)
    write_csv(OUT / "anchor_night.csv", anchor_rows, list(anchor_rows[0].keys()))

    n_bf = len(BALTIC_FREIGHT)
    n_other = len(OTHER_FLEETS)
    n_steps = len(list(timestamps()))
    print("BubbleGrid simulated night, 3 Nov 2026, 02:00-02:30 (SIMULATED DATA)")
    print(f"  anchors.csv       {len(anchors)} anchors")
    print(f"  night.csv         {len(trucks)} rows = {n_bf + n_other} trucks "
          f"({n_bf} Baltic Freight, {n_other} other) x {n_steps} steps of 30 s")
    print(f"  anchor_night.csv  {len(anchor_rows)} rows")
    print("Events:")
    labels = {
        "regional": "02:05-02:20 regional interference, SW Lithuania (A02 jammed)",
        "theft":    "02:08-      local jammer at Kaunas rest stop; "
                    "02:20- BF-07 driven away at 40 km/h, still jammed, position frozen",
        "fault":    "02:10-      device fault near Vilnius",
        "spoofing": "02:15-02:25 spoofing at Klaipėda port (A01 spoofed)",
    }
    for key, label in labels.items():
        ids = sorted(affected[key])
        bf = [i for i in ids if i.startswith("BF-")]
        print(f"  {label}")
        print(f"      {len(ids)} trucks affected; Baltic Freight: {', '.join(bf) or 'none'}")


if __name__ == "__main__":
    main()
