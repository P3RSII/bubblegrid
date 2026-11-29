"""BubbleGrid classifier: plain rules, no machine learning.

For one moment of the night it says, for every truck, WHY it may have lost
GPS: normal, regional, theft, fault or spoofing. Each verdict has a
confidence (high / medium / low), one action sentence and short reasons.

The rules, in order:
 0. A truck that goes SILENT (misses its 30 s report) while trucks within
    1 km of its last position flag jamming, and no truck farther out is
    jammed, is THEFT: thieves jam GPS and mobile data together. The trucks
    that flagged jamming are evidence (they stay normal), and the bubble
    reaches the farthest of them.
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
REPORT_EVERY = timedelta(seconds=30)   # trackers report every 30 s
SILENT_AFTER = timedelta(seconds=30)   # one missed report = silent
WITNESS_KM = 1.0              # trucks this close to a silent truck can be evidence
CONFINED_KM = 30              # no other jamming this close = the jammer is local

VERDICTS = {
    "normal":   ("Normal", ""),
    "regional": ("Regional interference", "Keep driving."),
    "theft":    ("Likely theft", "Call the police."),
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


def km_text(km):
    return f"{km:.0f} km" if km >= 1.5 else f"{km:.1f} km"


def short_name(anchor):
    """'Klaipėda–Gargždai (A1)' -> 'Klaipėda'."""
    return anchor["name"].split("–")[0].split(" (")[0]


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

    shared = [f"Trucks are hit across {extent_km(group):.0f} km at the same time, "
              f"so the source is far away and powerful."]
    if jammed_anchors:
        shared.append(f"The anchor near {short_name(jammed_anchors[0])} is hit too.")
    else:
        shared.append("No anchor in the area is hit yet, so we are less sure.")
    if others:
        shared.append(f"{others} of the {n} trucks belong to other fleets, "
                      f"so it is not a problem with our trucks.")

    for r in group:
        own = "This truck lost its position fix; it comes back after the area." if r["fix"] == 0 \
              else "This truck still has a fix but flags noise."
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
            first = f"Parked {mins} min with the engine off, and jammed since {hhmm(jammed_from)}."
        else:
            first = f"Stopped {mins} min with the engine on, and jammed since {hhmm(jammed_from)}."
        reasons = [f"Only trucks within about {max(radius_m, spread_m)} m are hit, "
                   f"so the jammer is right here.", first]
        if anchor is not None:
            reasons.append(f"The anchor {km_text(dist(centre, anchor))} away is "
                           + ("clean, so this is not regional interference." if anchor_clean
                              else f"{anchor['status']} too."))
        nearest_passer = min(passers.values(), default=None)
        if passers:
            reasons.append(f"A passing truck also flagged noise about {nearest_passer:.0f} m away.")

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
            result[tid] = verdict("normal", reasons=[
                f"Drove past a jammer about {d_m:.0f} m away. Evidence only; this truck is fine."])

    areas.append({"kind": "theft", "lat": centre["lat"], "lon": centre["lon"],
                  "radius_m": radius_m, "trucks": sorted(parked_ids),
                  "anchors": [anchor["id"]] if anchor else []})
    return set(passers)


def find_witnesses(tid, hist, t):
    """Trucks that flagged jamming within WITNESS_KM of a silent truck's last
    position since it went silent. Returns {truck_id: farthest flag in m}."""
    last = hist[tid][-1]
    since = last["t"] + REPORT_EVERY
    witnesses = {}
    for oid, h in hist.items():
        if oid == tid:
            continue
        flags = [dist(last, r) * 1000 for r in h
                 if since - REPORT_EVERY <= r["t"] <= t and r["jamming"] >= 1
                 and dist(last, r) <= WITNESS_KM]
        if flags:
            witnesses[oid] = max(flags)
    return witnesses


def classify_silent(tid, witnesses, hist, live, anchors, t, result, areas):
    """Theft: a truck goes silent while only trucks right around it flag jamming."""
    last = hist[tid][-1]
    since = last["t"] + REPORT_EVERY
    # Confined: no truck between WITNESS_KM and CONFINED_KM is jammed right now.
    if any(r["jamming"] >= 1 and WITNESS_KM < dist(last, r) <= CONFINED_KM for r in live.values()):
        return False

    radius_m = max(50, round(max(witnesses.values()) / 10) * 10)
    anchor = nearest_anchor(last, anchors)
    anchor_clean = anchor is not None and anchor["status"] == "clean"
    moving = [w for w in witnesses if not is_stationary(hist[w], t)]
    parked = len(witnesses) - len(moving)

    reasons = [f"Only trucks within about {radius_m} m are hit, so the jammer is right here."]
    if anchor is not None:
        reasons.append(f"The anchor {km_text(dist(last, anchor))} away is "
                       + ("clean, so this is not regional interference." if anchor_clean
                          else f"{anchor['status']} too."))
    reasons.append(f"{tid} went silent at {hhmm(since)} while its neighbors kept reporting.")
    who = []
    if parked:
        who.append(f"{parked} truck{'s' if parked > 1 else ''} parked beside it")
    if moving:
        who.append("a passing truck" if len(moving) == 1 else f"{len(moving)} passing trucks")
    reasons.append(f"{' and '.join(who).capitalize()} flagged jamming.")

    if anchor_clean and len(witnesses) >= 2:
        confidence = "high"
    elif anchor_clean or len(witnesses) >= 2:
        confidence = "medium"
    else:
        confidence = "low"
    silent_min = int((t - since + REPORT_EVERY).total_seconds() // 60)
    result[tid] = verdict("theft", confidence, reasons, bubble_radius_m=radius_m,
                          headline=f"Silent for {silent_min} min", silent_since=hhmm(since))

    for w, d_m in witnesses.items():
        result[w] = verdict("normal", reasons=[
            f"Flagged jamming about {d_m:.0f} m from a silent truck nearby (a jammer). "
            f"Evidence only; this truck is fine."])
    areas.append({"kind": "theft", "lat": last["lat"], "lon": last["lon"], "radius_m": radius_m,
                  "trucks": sorted([tid, *witnesses]), "silent": tid,
                  "anchors": [anchor["id"]] if anchor else []})
    return True


def classify_invisible(r, hist, anchors, result):
    h = hist[r["id"]]
    last_fix = next((x for x in reversed(h) if x["fix"]), None)
    reasons = [f"Moving while invisible: the engine is on and it drives {r['speed']:.0f} km/h, "
               f"but its GPS position is frozen.",
               f"GPS jammed since {hhmm(run_since(h, lambda x: x['jamming'] >= 1))}"
               + (f"; last real position at {hhmm(last_fix['t'])}." if last_fix else ".")]
    anchor = nearest_anchor(r, anchors)
    if anchor is not None and anchor["status"] == "clean":
        reasons.append(f"The anchor {km_text(dist(r, anchor))} from its last position is clean, "
                       f"so this is not regional interference.")
    reasons.append("Someone is driving it away with a jammer on board.")
    result[r["id"]] = verdict("theft", "high", reasons,
                              headline="Moving while invisible to GPS")


def classify_isolated(r, jammed, anchors, result):
    """A jammed truck no other rule explains. Never left as normal."""
    others = [o for o in jammed if o["id"] != r["id"]
              and dist(r, o) <= ISOLATED_CONTEXT_KM]
    jammed_anchors = [a for a in anchors if a["status"] == "jammed"
                      and dist(r, a) <= ISOLATED_CONTEXT_KM]
    own = "This truck lost its position fix." if r["fix"] == 0 else \
          "This truck still has a fix but flags noise."

    if others or jammed_anchors:
        reasons = [f"No other truck within {GROUP_LINK_KM} km is hit, but the same night "
                   f"has jamming nearby, so it is likely the same regional event."]
        if others:
            nearest = min(dist(r, o) for o in others)
            reasons.append(f"Other trucks {nearest:.0f} km away are hit too.")
        if jammed_anchors:
            a = min(jammed_anchors, key=lambda a: dist(r, a))
            reasons.append(f"The anchor near {short_name(a)}, {dist(r, a):.0f} km away, is hit.")
        result[r["id"]] = verdict("regional", "medium", reasons + [own])
    else:
        reasons = ["Only this truck flags jamming and nothing nearby is hit, "
                   "so the cause is unclear.",
                   f"No jammed trucks or anchors within {ISOLATED_CONTEXT_KM} km.", own]
        result[r["id"]] = verdict("regional", "low", reasons,
                                  action="Unclear. Call the driver.")


def classify_fault(r, hist, now, anchors, result):
    fine = [o for o in now.values()
            if o["id"] != r["id"] and o["fix"] == 1 and o["jamming"] == 0
            and dist(r, o) <= NEIGHBOUR_KM]
    lost_since = run_since(hist[r["id"]], lambda x: x["fix"] == 0 and x["jamming"] == 0)
    lost_for = now[r["id"]]["t"] - lost_since
    anchor = nearest_anchor(r, anchors)

    reasons = [f"It lost its position fix at {hhmm(lost_since)} but reports no jamming."]
    if fine:
        reasons.append(f"{len(fine)} truck{'s' if len(fine) > 1 else ''} within {NEIGHBOUR_KM} km "
                       f"{'are' if len(fine) > 1 else 'is'} fine, so it is not interference.")
    else:
        reasons.append(f"No other trucks within {NEIGHBOUR_KM} km to compare with.")
    if anchor is not None and anchor["status"] == "clean":
        reasons.append(f"The anchor near {short_name(anchor)} is clean.")
    reasons.append("So the tracker or its antenna is the likely problem.")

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
        where = f"The anchor at {short_name(anchor)}, {km_text(dist(anchor, r))} away,"
        if anchor["osnma_ok"] == 0:
            reasons = [f"{where} says the Galileo signatures fail, so signals here are faked."]
        else:
            reasons = [f"{where} sees GPS and Galileo disagree, so signals here are faked."]

        h = hist[r["id"]]
        if len(h) >= 2:
            jump_m = dist(h[-2], h[-1]) * 1000
            expected_m = h[-1]["speed"] / 3.6 * (h[-1]["t"] - h[-2]["t"]).total_seconds()
            if jump_m > expected_m + 100:
                parked = " while parked" if r["ignition"] == 0 else ""
                reasons.append(f"Its reported position jumped {jump_m:.0f} m{parked}.")
        if anchor["osnma_ok"] == 0 and anchor["agree"] == 0:
            reasons.append("GPS and Galileo positions disagree there.")
        reasons.append("No jamming flag: the signal is faked, not blocked.")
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
    last = {tid: h[-1] for tid, h in hist.items()}
    silent = {tid for tid, r in last.items() if t - r["t"] >= SILENT_AFTER}
    now = {tid: r for tid, r in last.items() if tid not in silent}   # trucks reporting now

    anchors = []
    for aid, a in night["anchors"].items():
        state = night["anchor_states"].get((aid, t))
        if state:
            anchors.append({**a, **state})

    result = {tid: verdict("normal") for tid in last}
    areas = []

    # 0. Silent trucks: theft if only the trucks right around them flag jamming
    witnesses_all = set()
    for tid in sorted(silent):
        witnesses = find_witnesses(tid, hist, t)
        if witnesses and classify_silent(tid, witnesses, hist, now, anchors, t, result, areas):
            witnesses_all |= set(witnesses)
        else:
            mins = int((t - last[tid]["t"]).total_seconds() // 60)
            result[tid] = verdict("fault", "low", [
                f"No messages for {mins} min and no truck nearby flags jamming, "
                f"so it may just be out of mobile coverage."])

    jammed = [r for r in now.values() if r["jamming"] >= 1 and r["id"] not in witnesses_all]
    invisible = {r["id"] for r in jammed if is_moving_invisible(hist[r["id"]], t)}

    # 1. Jammed trucks: regional group or local theft bubble
    in_regional, passers = set(), set(witnesses_all)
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
