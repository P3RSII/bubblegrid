# BubbleGrid — CASSINI Hackathon demo (Team Helix)

BubbleGrid tells a fleet dispatcher WHY a truck lost GPS:
regional interference (Kaliningrad EW), local jammer (likely theft),
device fault, or regional spoofing (positions untrusted).

It combines jamming flags from existing Teltonika truck trackers with a few
fixed roadside "anchors" (trusted Galileo OSNMA receivers), and measures the
size of the "interference bubble". Other fleets' trucks are anonymous context:
they show whether a problem is local or regional.

Architecture:
- Python does all the thinking: generate_data.py (simulated data),
  classifier.py (rules), export.py (writes web/data/night.json).
- web/index.html only displays results. No classification logic in JS.
- Visual design: follow DESIGN-BRIEF.md and the images in design/refs/ exactly.

Rules:
- No machine learning. Plain, readable rules I can explain to a jury.
- All truck data is SIMULATED and labelled as such in the UI.
- Confidence is only high / medium / low. Never fake percentages.
- Statuses are named: normal, regional, theft, fault, spoofing.
  Colours for them are defined only in DESIGN-BRIEF.md.
- Demo point of view: dispatcher of "Baltic Freight" (BF-01..BF-15);
  other fleets are anonymous, no IDs shown.
- Small, readable code. Commit-sized steps.
