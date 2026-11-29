"""Export the classified night to web/data/night.json for the dispatcher page.

Runs classify_moment() for every 30-second moment and writes, per moment:
truck positions, fleet and status; anchor statuses with their 4 checks;
bubbles (centre, radius, status, label); and incident cards for Baltic
Freight trucks. The page only displays this file: no rules live in JS.

Other fleets are anonymous: they get a neutral key ("o01"), never an ID.

Run:  python export.py
"""

import json
import sys
from datetime import timedelta
from pathlib import Path

from classifier import VERDICTS, classify_moment, distance_km, load

OUT = Path(__file__).parent / "web" / "data" / "night.json"
FLEET = "Baltic Freight"
NOISE_OK_BELOW = 30  # anchor noise level above this fails the noise check

PLACES = [
    ("Klaipėda port", 55.700, 21.130),
    ("Klaipėda", 55.703, 21.144),
    ("Gargždai", 55.712, 21.395),
    ("Šilutė", 55.349, 21.483),
    ("Tauragė", 55.252, 22.290),
    ("Pagėgiai", 55.137, 21.913),
    ("Kryžkalnis", 55.530, 22.905),
    ("Raseiniai", 55.381, 23.116),
    ("Kaunas", 54.898, 23.903),
    ("Kaunas A1 truck stop", 54.8862, 24.1835),
    ("Kaišiadorys", 54.866, 24.452),
    ("Elektrėnai", 54.786, 24.661),
    ("Vievis", 54.770, 24.800),
    ("Vilnius", 54.687, 25.279),
    ("Marijampolė", 54.559, 23.354),
    ("Kalvarija", 54.415, 23.222),
    ("Kėdainiai", 55.288, 23.974),
    ("Jonava", 55.083, 24.279),
    ("Panevėžys", 55.734, 24.357),
    ("Pasvalys", 56.061, 24.403),
    ("Šiauliai", 55.934, 23.315),
]


def place_name(lat, lon):
    name, plat, plon = min(PLACES, key=lambda p: distance_km(lat, lon, p[1], p[2]))
    d = distance_km(lat, lon, plat, plon)
    return name if d <= 3 else f"near {name}"


def round_to(x, step):
    return int(round(x / step) * step)


def anchor_checks(state):
    """The 4 lights in the anchor popup: 1 passed, 0 failed, -1 cannot be checked."""
    return {
        "osnma": state["osnma_ok"],
        "noise": 1 if state["noise"] < NOISE_OK_BELOW else 0,
        "clock": state["clock_ok"],
        "agree": state["agree"],
    }


def bubble_from_area(area, verdicts, now):
    kind = area["kind"]
    bf = [tid for tid in area["trucks"] if tid.startswith("BF-")]
    if kind == "theft":
        # A stolen truck driving away while invisible still belongs to its bubble.
        for tid, v in verdicts.items():
            if (tid.startswith("BF-") and v["status"] == "theft" and tid not in bf
                    and distance_km(now[tid]["lat"], now[tid]["lon"],
                                    area["lat"], area["lon"]) <= 1):
                bf.append(tid)
        radius_m = area["radius_m"]
        shown = round_to(radius_m, 50) if radius_m >= 100 else radius_m
        label, size = f"About {shown} m", f"{shown} m"
    elif kind == "regional":
        radius_m = round(area["radius_km"] * 1000)
        label = "Regional interference — no theft alarm"
        size = f"≈ {round_to(area['radius_km'] * 2, 10)} km"
    else:
        radius_m = round(area["radius_km"] * 1000)
        label, size = "Positions untrusted", f"≈ {area['radius_km']} km"
    return {"status": kind, "lat": round(area["lat"], 6), "lon": round(area["lon"], 6),
            "radius_m": radius_m, "label": label, "size": size,
            "fleet_trucks": sorted(bf), "anchors": area["anchors"]}


def measure(tid, v, areas, row):
    """The mono size line on the incident card."""
    if v["status"] == "theft":
        if v.get("bubble_radius_m"):
            r = v["bubble_radius_m"]
            return f"bubble ≈ {round_to(r, 50) if r >= 100 else r} m"
        return "position frozen, truck moving"
    for a in areas:
        if tid in a["trucks"] and a["kind"] == v["status"]:
            if a["kind"] == "regional":
                return f"area ≈ {round_to(a['radius_km'] * 2, 10)} km"
            if a["kind"] == "spoofing":
                return f"zone ≈ {a['radius_km']} km"
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    night = load()
    times = sorted({r["t"] for rows in night["trucks"].values() for r in rows})
    others = sorted(t for t in night["trucks"] if not t.startswith("BF-"))
    anon = {tid: f"o{i + 1:02d}" for i, tid in enumerate(others)}

    status_since = {}   # truck -> (status, since)
    events, seen = [], set()
    moments = []

    for t in times:
        verdicts, areas = classify_moment(night, t)
        # Last record per truck; a silent truck stays at its last known position.
        now = {tid: [r for r in rows if r["t"] <= t][-1]
               for tid, rows in night["trucks"].items()}

        trucks, incidents = [], {}
        for tid in sorted(now):
            r, v = now[tid], verdicts[tid]
            silent = r["t"] < t
            prev = status_since.get(tid)
            if prev is None or prev[0] != v["status"]:
                status_since[tid] = (v["status"], t)
                if tid.startswith("BF-") and v["status"] != "normal" and prev is not None:
                    key = (t, v["status"])
                    if key not in seen:
                        seen.add(key)
                        events.append({"t": t.strftime("%H:%M:%S"), "status": v["status"]})
            is_bf = r["fleet"] == FLEET
            trucks.append({
                "key": tid if is_bf else anon[tid],
                "id": tid if is_bf else None,
                "fleet": "bf" if is_bf else "other",
                "lat": round(r["lat"], 6), "lon": round(r["lon"], 6),
                "status": v["status"], "confidence": v["confidence"],
                # Raw tracker signals the page may show (no rules): silent = no
                # report this moment; jamming = the AVL 318 flag it just sent.
                "silent": silent,
                "silent_min": int((t - r["t"]) / timedelta(minutes=1)) if silent else 0,
                "jamming": 0 if silent else r["jamming"],
            })
            if is_bf:
                since = status_since[tid][1]
                incidents[tid] = {
                    "id": tid,
                    "status": v["status"],
                    "label": v["label"],
                    "headline": v.get("headline"),
                    "confidence": v["confidence"],
                    "action": v["action"],
                    "reasons": v["reasons"],
                    "measure": measure(tid, v, areas, r),
                    "place": place_name(r["lat"], r["lon"]),
                    "minutes": int((t - since) / timedelta(minutes=1)),
                    "silent": silent,
                    "lat": round(r["lat"], 6), "lon": round(r["lon"], 6),
                }

        anchors = []
        for aid in night["anchors"]:
            state = night["anchor_states"][(aid, t)]
            anchors.append({"id": aid, "status": state["status"],
                            "noise": state["noise"], "checks": anchor_checks(state)})

        moments.append({
            "t": t.strftime("%H:%M:%S"),
            "trucks": trucks,
            "anchors": anchors,
            "bubbles": [bubble_from_area(a, verdicts, now) for a in areas],
            "incidents": incidents,
        })

    data = {
        "meta": {
            "fleet": FLEET,
            "date": times[0].strftime("%Y-%m-%d"),
            "start": times[0].strftime("%H:%M:%S"),
            "end": times[-1].strftime("%H:%M:%S"),
            "step_s": 30,
            "simulated": True,
            "footnote": "Fleet and anchor data are simulated.",
            "labels": {s: label for s, (label, _) in VERDICTS.items()},
        },
        "anchors": [{"id": a["id"], "name": a["name"], "lat": a["lat"], "lon": a["lon"]}
                    for a in night["anchors"].values()],
        "events": events,
        "moments": moments,
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"Wrote {OUT.relative_to(Path(__file__).parent)}: {len(moments)} moments, "
          f"{OUT.stat().st_size // 1024} KB (SIMULATED DATA)")
    for e in events:
        print(f"  event {e['t']}  {e['status']}")


if __name__ == "__main__":
    main()
