"""BubbleGrid classifier: plain rules, no machine learning.

For one moment of the night it says, for every truck, WHY it may have lost
GPS: normal, regional, theft, fault or spoofing. Each verdict has a
confidence (high / medium / low), one action sentence and short reasons.

The rules, in order:
 1. Group jammed trucks (jamming >= 1) by chaining neighbours within 60 km.
    - A group wider than 5 km is REGIONAL interference.
    - A compact group is a local bubble. Its stationary trucks are THEFT;
      trucks just driving past stay normal and only add a reason.
 2. A jammed truck that is moving while invisible (engine on, CAN speed > 0,
    reported position frozen for >= 1 min) is THEFT, high confidence,
    unless it is inside a regional group (driving through regional
    interference looks the same).
 3. Any other jammed truck: REGIONAL (medium) if other jamming or a jammed
    anchor is active within 100 km, otherwise REGIONAL (low), "Unclear.
    Call the driver." A jammed truck is never "normal", except a truck
    driving past a theft bubble.
 4. A truck with no fix and no jamming flag, while trucks around it are
    fine, is a device FAULT.
 5. An anchor whose Galileo signature check fails, or whose GPS and Galileo
    positions disagree, is spoofed. Trucks within 10 km that show no jamming
    become SPOOFING (positions untrusted). Jammed trucks keep their verdict.

Anchor checks use 1 = passed, 0 = failed, -1 = cannot be checked (jammed).
"""

import csv
import math
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"

GROUP_LINK_KM = 60            # jammed trucks closer than this belong together
REGIONAL_MIN_EXTENT_KM = 5    # a group wider than this is regional
ISOLATED_CONTEXT_KM = 100     # other jamming this close explains a lone truck
SPOOF_RADIUS_KM = 10          # trucks this close to a spoofed anchor
STATIONARY_MIN = timedelta(minutes=2)
FROZEN_MIN = timedelta(minutes=1)  # frozen position while driving = invisible
LONG_PARK = timedelta(minutes=5)
PASSER_LOOKBACK = timedelta(minutes=2)
PASSER_MAX_M = 1000           # passing trucks this close add a theft reason
NEIGHBOUR_KM = 30             # for the fault rule
ANCHOR_NEAR_KM = 30           # an anchor this close can confirm or deny

VERDICTS = {
    "normal":   ("Normal", ""),
    "regional": ("Regional interference",
                 "Known wide-area jamming. Keep watching; act only if a truck stops."),
    "theft":    ("Likely theft", "Call the driver and security now."),
    "fault":    ("Device fault", "Call the driver to confirm, then book a tracker check."),
    "spoofing": ("Positions untrusted", "Do not trust positions here. Confirm by phone."),
}


# --- Geometry ----------------------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def dist(a, b):
    """Distance in km between two things that have lat/lon."""
    return distance_km(a["lat"], a["lon"], b["lat"], b["lon"])


def centroid(points):
    return {"lat": sum(p["lat"] for p in points) / len(points),
            "lon": sum(p["lon"] for p in points) / len(points)}


def extent_km(points):
    """Largest distance between any two points."""
    return max((dist(a, b) for a in points for b in points), default=0.0)


def hhmm(t):
    return t.strftime("%H:%M")


# --- Loading -----------------------------------------------------------------

def load(data_dir=DATA):
    def read(name):
        with open(Path(data_dir) / name, encoding="utf-8") as f:
            return list(csv.DictReader(f))

    trucks = {}
    for r in read("night.csv"):
        trucks.setdefault(r["truck_id"], []).append({
            "t": datetime.fromisoformat(r["timestamp"]),
            "id": r["truck_id"],
            "fleet": r["fleet"],
            "lat": float(r["lat"]),
            "lon": float(r["lon"]),
            "speed": float(r["speed_kmh"]),
            "ignition": int(r["ignition"]),
            # AVL 69 GNSS Status: 1 = GNSS ON with fix, 2 = GNSS ON without fix
            "fix": 1 if int(r["gnss_status"]) == 1 else 0,
            "jamming": int(r["jamming"]),
            "gsm": int(r["gsm_online"]),
        })

    anchors = {a["anchor_id"]: {"id": a["anchor_id"], "name": a["name"],
                                "lat": float(a["lat"]), "lon": float(a["lon"])}
               for a in read("anchors.csv")}

    anchor_states = {}
    for r in read("anchor_night.csv"):
        anchor_states[(r["anchor_id"], datetime.fromisoformat(r["timestamp"]))] = {
            "status": r["status"],
            "noise": float(r["noise_level"]),
            "osnma_ok": int(r["osnma_ok"]),
            "clock_ok": int(r["clock_ok"]),
            "agree": int(r["gps_galileo_agree"]),
        }
    return {"trucks": trucks, "anchors": anchors, "anchor_states": anchor_states}


# --- Truck history helpers ----------------------------------------------------

def stationary_since(hist):
    """When the truck stopped, or None if it is moving.

    Stationary = same reported position, and it was standing still (speed 0)
    the last time it had a fix. The second part matters: a moving truck that
    loses its fix also repeats its last position, but it was not parked.
    """
    now = hist[-1]
    since = now["t"]
    for r in reversed(hist):
        if (r["lat"], r["lon"]) != (now["lat"], now["lon"]):
            break
        since = r["t"]
    last_fix = next((r for r in reversed(hist) if r["fix"]), None)
    if last_fix is None or last_fix["speed"] > 0:
        return None
    return since


def is_stationary(hist, t):
    since = stationary_since(hist)
    return since is not None and t - since >= STATIONARY_MIN


def frozen_since(hist):
    """Start of the current run where the reported position has not changed."""
    now = hist[-1]
    return run_since(hist, lambda r: (r["lat"], r["lon"]) == (now["lat"], now["lon"]))


def is_moving_invisible(hist, t):
    """Engine on and wheels turning, but GPS position frozen while jammed.

    speed_kmh here comes from the vehicle CAN bus, not from GNSS, so it is
    still reported when the tracker has no fix.
    """
    r = hist[-1]
    return (r["jamming"] >= 1 and r["ignition"] == 1 and r["speed"] > 0
            and t - frozen_since(hist) >= FROZEN_MIN)


def run_since(hist, condition):
    """Start time of the current unbroken run where condition(row) holds."""
    since = None
    for r in reversed(hist):
        if not condition(r):
            break
        since = r["t"]
    return since


def is_spoofed(anchor):
    """Only a failed check counts. -1 (cannot be checked) is not spoofing."""
    return anchor["osnma_ok"] == 0 or anchor["agree"] == 0


def nearest_anchor(point, anchors):
    best = min(anchors, key=lambda a: dist(point, a), default=None)
    if best is None or dist(point, best) > ANCHOR_NEAR_KM:
        return None
    return best


# --- Grouping ----------------------------------------------------------------

def group_jammed(rows):
    """Single-link grouping: chain jammed trucks that are within GROUP_LINK_KM."""
    unvisited = list(rows)
    groups = []
    while unvisited:
        group = [unvisited.pop()]
        i = 0
        while i < len(group):
            near = [r for r in unvisited if dist(group[i], r) <= GROUP_LINK_KM]
            for r in near:
                unvisited.remove(r)
            group += near
            i += 1
        groups.append(group)
    return groups


# --- Verdicts ----------------------------------------------------------------

def verdict(status, confidence=None, reasons=(), action=None, **extra):
    label, default_action = VERDICTS[status]
    action = default_action if action is None else action
    return {"status": status, "label": label, "confidence": confidence,
            "action": action, "reasons": list(reasons)[:4], **extra}


def classify_regional(group, anchors, result, areas):
    centre = centroid(group)
    radius_km = max(dist(centre, r) for r in group)
    jammed_anchors = [a for a in anchors
                      if a["status"] == "jammed" and dist(centre, a) <= radius_km + 10]
    others = sum(1 for r in group if r["fleet"] != "Baltic Freight")
    n = len(group)

    if n >= 3 and jammed_anchors:
        confidence = "high"
    elif n >= 3 or jammed_anchors:
        confidence = "medium"
    else:
        confidence = "low"

    shared = [f"{n} trucks across about {extent_km(group):.0f} km flag jamming"]
    if others:
        shared.append(f"{others} of them belong to other fleets")
    if jammed_anchors:
        shared.append(f"Anchor {jammed_anchors[0]['name']} is jammed")
    else:
        shared.append("No anchor in the area confirms it yet")

    for r in group:
        own = "This truck has no position fix" if r["fix"] == 0 else \
              "This truck still has a fix but flags noise"
        result[r["id"]] = verdict("regional", confidence, shared + [own])

    areas.append({"kind": "regional", "lat": centre["lat"], "lon": centre["lon"],
                  "radius_km": round(radius_km, 1), "trucks": sorted(r["id"] for r in group),
                  "anchors": [a["id"] for a in jammed_anchors]})


def classify_local(group, hist, anchors, t, invisible, result, areas):
    """Theft bubble from stationary trucks. Returns ids of trucks driving past."""
    parked = [r for r in group
              if r["id"] not in invisible and is_stationary(hist[r["id"]], t)]
    if not parked:
        return set()  # no stationary cluster: rule 3 handles these trucks

    centre = centroid(parked)
    radius_m = max(dist(centre, r) for r in parked) * 1000
    radius_m = max(50, math.ceil(radius_m / 10) * 10)
    spread_m = round(extent_km(parked) * 1000 / 10) * 10

    # Moving trucks that flagged jamming near the bubble recently. They only
    # add a reason; they are not part of the bubble radius.
    passers = {}
    parked_ids = {r["id"] for r in parked}
    for tid, h in hist.items():
        if tid in parked_ids or tid in invisible or is_stationary(h, t):
            continue
        near = [dist(centre, r) * 1000 for r in h
                if t - r["t"] <= PASSER_LOOKBACK and r["jamming"] >= 1
                and dist(centre, r) * 1000 <= PASSER_MAX_M]
        if near:
            passers[tid] = min(near)

    anchor = nearest_anchor(centre, anchors)
    anchor_clean = anchor is not None and anchor["status"] == "clean"

    for r in parked:
        h = hist[r["id"]]
        parked_for = t - stationary_since(h)
        jammed_from = run_since(h, lambda x: x["jamming"] >= 1)
        mins = int(parked_for.total_seconds() // 60)

        if r["ignition"] == 0:
            first = f"Parked {mins} min, jamming since {hhmm(jammed_from)}"
        else:
            first = f"Stopped {mins} min with engine on, jamming since {hhmm(jammed_from)}"
        reasons = [first]
        if len(parked) > 1:
            reasons.append(f"{len(parked) - 1} other parked truck"
                           f"{'s' if len(parked) > 2 else ''} jammed within {spread_m} m")
        if anchor is not None:
            reasons.append(f"Anchor {anchor['name']}, {dist(centre, anchor):.1f} km away, "
                           f"is {'clean' if anchor_clean else anchor['status']}")
        nearest_passer = min(passers.values(), default=None)
        if len(passers) == 1:
            reasons.append(f"A passing truck also flagged noise {nearest_passer:.0f} m away")
        elif passers:
            reasons.append(f"{len(passers)} passing trucks also flagged noise, "
                           f"nearest {nearest_passer:.0f} m away")

        long_park = parked_for >= LONG_PARK
        if long_park and anchor_clean:
            confidence = "high"
        elif long_park or anchor_clean:
            confidence = "medium"
        else:
            confidence = "low"
        result[r["id"]] = verdict("theft", confidence, reasons, bubble_radius_m=radius_m)

    # Trucks driving past stay normal, with the reason they flagged jamming.
    for tid, d_m in passers.items():
        if result[tid]["status"] == "normal":
            result[tid] = verdict("normal", reasons=[f"Drove past a jammer {d_m:.0f} m away"])

    areas.append({"kind": "theft", "lat": centre["lat"], "lon": centre["lon"],
                  "radius_m": radius_m, "trucks": sorted(parked_ids),
                  "anchors": [anchor["id"]] if anchor else []})
    return set(passers)


def classify_invisible(r, hist, anchors, result):
    h = hist[r["id"]]
    last_fix = next((x for x in reversed(h) if x["fix"]), None)
    reasons = [f"Truck is moving while invisible to GPS "
               f"(position frozen, engine on, {r['speed']:.0f} km/h)",
               f"Jamming since {hhmm(run_since(h, lambda x: x['jamming'] >= 1))}"]
    if last_fix is not None:
        reasons.append(f"Last real position fix at {hhmm(last_fix['t'])}")
    anchor = nearest_anchor(r, anchors)
    if anchor is not None and anchor["status"] == "clean":
        reasons.append(f"Anchor {anchor['name']}, {dist(r, anchor):.1f} km from "
                       f"the last position, is clean")
    result[r["id"]] = verdict("theft", "high", reasons,
                              headline="Moving while invisible to GPS")


def classify_isolated(r, jammed, anchors, result):
    """A jammed truck no other rule explains. Never left as normal."""
    others = [o for o in jammed if o["id"] != r["id"]
              and dist(r, o) <= ISOLATED_CONTEXT_KM]
    jammed_anchors = [a for a in anchors if a["status"] == "jammed"
                      and dist(r, a) <= ISOLATED_CONTEXT_KM]
    own = "This truck has no position fix" if r["fix"] == 0 else \
          "This truck still has a fix but flags noise"

    if others or jammed_anchors:
        reasons = [f"No other jammed truck within {GROUP_LINK_KM} km"]
        if others:
            nearest = min(dist(r, o) for o in others)
            reasons.append(f"Other trucks {nearest:.0f} km away also flag jamming")
        if jammed_anchors:
            a = min(jammed_anchors, key=lambda a: dist(r, a))
            reasons.append(f"Anchor {a['name']}, {dist(r, a):.0f} km away, is jammed")
        result[r["id"]] = verdict("regional", "medium", reasons + [own])
    else:
        reasons = ["Only this truck flags jamming",
                   f"No jammed trucks or anchors within {ISOLATED_CONTEXT_KM} km", own]
        result[r["id"]] = verdict("regional", "low", reasons,
                                  action="Unclear. Call the driver.")


def classify_fault(r, hist, now, anchors, result):
    fine = [o for o in now.values()
            if o["id"] != r["id"] and o["fix"] == 1 and o["jamming"] == 0
            and dist(r, o) <= NEIGHBOUR_KM]
    lost_since = run_since(hist[r["id"]], lambda x: x["fix"] == 0 and x["jamming"] == 0)
    lost_for = now[r["id"]]["t"] - lost_since
    anchor = nearest_anchor(r, anchors)

    reasons = [f"No position fix since {hhmm(lost_since)}",
               "Tracker reports no jamming"]
    if fine:
        reasons.append(f"{len(fine)} truck{'s' if len(fine) > 1 else ''} "
                       f"within {NEIGHBOUR_KM} km {'are' if len(fine) > 1 else 'is'} fine")
    else:
        reasons.append(f"No other trucks within {NEIGHBOUR_KM} km to compare")
    if anchor is not None and anchor["status"] == "clean":
        reasons.append(f"Anchor {anchor['name']} is clean")

    if len(fine) >= 2 and lost_for >= STATIONARY_MIN:
        confidence = "high"
    elif fine:
        confidence = "medium"
    else:
        confidence = "low"
    result[r["id"]] = verdict("fault", confidence, reasons)


def classify_spoofing(anchor, hist, now, result, areas):
    inside = [r for r in now.values()
              if r["jamming"] == 0 and dist(anchor, r) <= SPOOF_RADIUS_KM]
    confidence = "high" if anchor["osnma_ok"] == 0 and anchor["agree"] == 0 else "medium"

    for r in inside:
        reasons = []
        where = f"Anchor {anchor['name']}, {dist(anchor, r):.1f} km away"
        if anchor["osnma_ok"] == 0:
            reasons.append(f"{where}: Galileo signature check fails")
        else:
            reasons.append(f"{where}: GPS and Galileo disagree")
        if anchor["osnma_ok"] == 0 and anchor["agree"] == 0:
            reasons.append("GPS and Galileo positions disagree there")
        if anchor["clock_ok"] == 0:
            reasons.append("The anchor's clock jumped")

        h = hist[r["id"]]
        if len(h) >= 2:
            jump_m = dist(h[-2], h[-1]) * 1000
            expected_m = h[-1]["speed"] / 3.6 * (h[-1]["t"] - h[-2]["t"]).total_seconds()
            if jump_m > expected_m + 100:
                parked = " while parked" if r["ignition"] == 0 else ""
                reasons.append(f"Reported position jumped {jump_m:.0f} m{parked}")
        reasons.append("No jamming flag: the signal is faked, not blocked")
        result[r["id"]] = verdict("spoofing", confidence, reasons)

    areas.append({"kind": "spoofing", "lat": anchor["lat"], "lon": anchor["lon"],
                  "radius_km": SPOOF_RADIUS_KM, "trucks": sorted(r["id"] for r in inside),
                  "anchors": [anchor["id"]]})


def classify_at(night, t):
    """Classify every truck at time t. Returns (verdicts by truck_id, areas)."""
    if isinstance(t, str):
        t = datetime.fromisoformat(t)

    hist = {}
    for tid, rows in night["trucks"].items():
        h = [r for r in rows if r["t"] <= t]
        if h:
            hist[tid] = h
    now = {tid: h[-1] for tid, h in hist.items()}

    anchors = []
    for aid, a in night["anchors"].items():
        state = night["anchor_states"].get((aid, t))
        if state:
            anchors.append({**a, **state})

    result = {tid: verdict("normal") for tid in now}
    areas = []

    jammed = [r for r in now.values() if r["jamming"] >= 1]
    invisible = {r["id"] for r in jammed if is_moving_invisible(hist[r["id"]], t)}

    # 1. Jammed trucks: regional group or local theft bubble
    in_regional, passers = set(), set()
    for group in group_jammed(jammed):
        if extent_km(group) >= REGIONAL_MIN_EXTENT_KM:
            classify_regional(group, anchors, result, areas)
            in_regional |= {r["id"] for r in group}
        else:
            passers |= classify_local(group, hist, anchors, t, invisible, result, areas)

    # 2. Moving while invisible (not when driving through regional jamming)
    for r in jammed:
        if r["id"] in invisible and r["id"] not in in_regional:
            classify_invisible(r, hist, anchors, result)

    # 3. A jammed truck is never normal, except one driving past a bubble
    for r in jammed:
        if result[r["id"]]["status"] == "normal" and r["id"] not in passers:
            classify_isolated(r, jammed, anchors, result)

    # 4. Device fault: no fix, no jamming flag
    for r in now.values():
        if r["fix"] == 0 and r["jamming"] == 0:
            classify_fault(r, hist, now, anchors, result)

    # 5. Spoofing around anchors whose checks fail (jammed trucks excluded)
    for a in anchors:
        if is_spoofed(a):
            classify_spoofing(a, hist, now, result, areas)

    return result, areas


def classify_moment(night, t):
    """One 30-second moment of the night: (verdicts by truck_id, areas)."""
    return classify_at(night, t)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    when = sys.argv[1] if len(sys.argv) > 1 else "2026-11-03T02:12:00"
    verdicts, areas = classify_at(load(), when)
    print(f"Verdicts at {when} (SIMULATED DATA)")
    for tid, v in sorted(verdicts.items()):
        if v["status"] != "normal":
            print(f"  {tid:6} {v['label']:22} {v['confidence']:6} | " + "; ".join(v["reasons"]))
    for a in areas:
        size = f"{a['radius_m']} m" if "radius_m" in a else f"{a['radius_km']} km"
        print(f"  area {a['kind']:9} radius {size}, trucks: {', '.join(a['trucks']) or '-'}")
