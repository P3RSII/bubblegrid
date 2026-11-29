# HANDOFF — BubbleGrid (CASSINI Hackathon, Team Helix)
Deadline: submit on TAIKAI by Sun 29 Nov 15:00 (closes 16:00 Kaunas).

## What BubbleGrid is
Tells a fleet dispatcher WHY a truck lost GPS: regional interference
(Kaliningrad), local jammer (likely theft), device fault, or spoofing.
Combines Teltonika jamming flags (AVL 318: 0 none, 1 warning, 2 critical)
from many trucks with ~10 roadside Galileo OSNMA anchors, and measures the
size of the "interference bubble". No new hardware on trucks.

## Done (all on GitHub, main branch)
- generate_data.py → data/: one simulated night, 3 Nov 2026 02:00–02:30,
  45 trucks (15 "Baltic Freight" BF-01..15, 30 other fleets), 9 anchors.
  Events: regional 02:05–02:20 (Klaipėda–Šilutė–Tauragė, anchor A02
  jammed, checks = -1); theft from 02:08 at a real A1 rest stop near
  Kaunas (BF-07, X-01, X-02 within ~100 m, anchor A05 "Kaunas east (A1)"
  ~2 km away clean); BF-07 driven away from 02:20 (engine on, CAN speed,
  position frozen); fault BF-12 near Vievis from 02:10 (no fix, no
  jamming); spoofing 02:15–02:25 at Klaipėda port (anchor A01 checks = 0).
- Theft event (current): from 02:08 BF-07 goes SILENT (no records 02:08–02:20,
  GPS and mobile jammed together). X-01 (~35 m, jamming 2) and X-02 (~70 m,
  jamming 1) flag jamming 02:08–02:13:30 and keep 4G; X-27 (02:08) and X-24
  (02:10) pass on the A1 and flag noise ~200 m away; A05 2 km away clean.
  BF-07 reappears at 02:20 driven away (moving while invisible).
- classifier.py: plain rules, applied in this order (as in the code):
  0. Silent truck (missed its 30 s report) + trucks within 1 km of its last
     position flagged jamming since then + no jammed truck 1–30 km away →
     theft ("Call the police."). Those trucks are evidence and stay normal.
     Bubble = farthest flagging truck (≈ 200 m). High if the nearest anchor
     is clean and ≥ 2 trucks flagged. A silent truck with no such evidence
     → fault, low ("may just be out of mobile coverage").
  1. Group jammed trucks (jamming ≥ 1) by chaining neighbours within 60 km.
     - Group wider than 5 km → regional. Confidence: high if ≥ 3 trucks
       and a jammed anchor in the area, medium if only one of those, else low.
     - Compact group (< 5 km) → its stationary trucks are theft. Stationary
       = same position ≥ 2 min and speed 0 at its last fix. No distance
       limit between them; the bubble radius is their spread (min 50 m).
       Confidence: high if parked ≥ 5 min and the nearest anchor (≤ 30 km)
       is clean, medium if one of those, else low. Moving trucks that
       flagged jamming within 1 km in the last 2 min stay normal and are
       added as a reason ("a passing truck also flagged noise 299 m away").
  2. Moving while invisible: jamming ≥ 1 + engine on + CAN speed > 0 +
     position frozen ≥ 1 min → theft, high. Not applied inside a regional
     group (driving through regional jamming looks the same).
  3. Any other jammed truck → regional: medium if other jamming or a jammed
     anchor is within 100 km, else low ("Unclear. Call the driver.").
     A jammed truck is never normal, except one driving past a theft bubble.
  4. Fault: no fix and no jamming flag. High if ≥ 2 fine trucks within
     30 km and no fix for ≥ 2 min, medium if ≥ 1 fine truck, else low.
  5. Spoofing: an anchor with osnma_ok = 0 or gps_galileo_agree = 0
     (-1 = jammed, cannot be checked, does not count). Trucks within 10 km
     with jamming = 0 → spoofing (overrides fault); jammed trucks keep their
     jamming verdict. High if both checks fail, else medium.
  Everything else → normal.
- test_classifier.py: 24 tests, all pass.
- Column gnss_fix renamed to gnss_status with Teltonika AVL 69 values
  (1 = GNSS ON with fix, 2 = GNSS ON without fix). The classifier reads it
  as fix / no fix; all verdicts unchanged (night.json identical).
- export.py → web/data/night.json; web/index.html = dispatcher screen
  (MapLibre, NASA Black Marble night basemap, dark street map on zoom,
  timeline + Play, Dispatcher/Network toggle, anchor 4-check popups,
  "D" key = scripted ~30 s demo tour for screen recording).

## Redesign pass: done in web/index.html (screenshot pass skipped; D-key
## tour and click-through not re-checked since the redesign)
1. Alert system: big theft banner (stays until acknowledged, "Show on
   map"), smaller toasts for spoofing/fault/regional, stacked, max 3.
2. Map readability: fit tightly to Lithuania, no camera jumps, dim night
   lights (~0.35), Lithuania border + main highways (A1, A12, A5, A9),
   only Lithuanian city labels (+ Kaliningrad, Riga).
3. Trucks with dark outline so they never look like city lights; fault =
   hollow grey ring; incidents drawn above anchors; BF labels offset.
4. Anchors quieter: small outlined mint diamonds.
5. Area labels as pills with collision avoidance (regional and spoofing
   must not overlap).
6. Layout: full-height right sidebar (list + auto-selected incident card),
   chips never covered, footnote and attribution don't overlap.
7. Consistent counts: Dispatcher view = Baltic Freight only.
Then screenshots at 02:08, 02:11 (theft banner), 02:12 (BF-07 card zoomed
to rest stop), 02:18 (regional + spoofing) and fix mismatches.

## Still to do after that
- Record a 30 s, 1920x1080, 60 fps silent video of the D-key tour (OBS),
  give it to the website team.
- Commit and push after every working step.

## Facts to keep correct
- AVL 318 jamming: 0 none, 1 warning (fix kept ≥ 5 s), 2 critical (no fix).
  Teltonika has a configurable Jamming Detection Delay (example default
  60 s); jamming detection must be enabled and needs recent firmware.
- AVL 24 speed is GNSS speed; "moving while invisible" needs CAN-bus speed.
- All truck data is simulated and labelled as such. Confidence is only
  high/medium/low. No fake percentages.
