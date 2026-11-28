# BubbleGrid dispatcher demo — design brief

## Tone
Beautiful and serious. A night-time operations room seen from space.
Calm by default; colour only where something needs a human.
It must feel like the same product as our presentation website
(see design/refs/website-bubble.jpg and design/refs/website-pricing.jpg).

## References (design/refs/)
1. google-maps-satellite.png
   TAKE: full-bleed map as the whole screen; UI floats on top of the map in
   small panels; the row of filter chips along the top; zoom controls
   bottom-right; place names on the map.
   SKIP: white panels, Google colours, POI pins, busy labels, search box,
   layers thumbnail.
2. website-bubble.jpg
   TAKE: near-black navy, coral/orange glow for danger, the dashed bubble circle
   with a small label ("About 200 m"), the mint diamond for a clean Galileo
   anchor, the dark navy street map with roads and buildings for close zoom,
   short plain-language verdict ("This is a thief's jammer. Call the police
   now."), small grey footnote "Fleet positions are simulated".
3. website-pricing.jpg
   TAKE: typography (large light geometric display font, clean sans body),
   mint highlight colour for positive statements, warm glowing points.
   SKIP: the globe.
4. night-lights.png
   TAKE: the feeling of Earth at night from space — dark land, glowing
   settlements and roads.
   SKIP: the strong yellow colour of the lights.

## Map
- MapLibre GL JS. Default basemap = NASA Black Marble night lights (NASA GIBS
  tiles, layer VIIRS_Black_Marble, EPSG:3857, GoogleMapsCompatible, max
  native zoom 8). Feel: Earth at night seen from space, like our website.
- Re-tint the lights COOL: desaturate them and shift towards a soft pale
  white-blue glow, slightly dimmed (raster saturation ~-0.8, brightness max
  ~0.75, adjust hue towards blue if needed). All warm colours on screen must
  be reserved for incidents.
- Above zoom ~9, cross-fade to a dark vector street basemap (roads and
  buildings in dark navy/blue-grey, like design/refs/website-bubble.jpg), e.g.
  CARTO Dark Matter or an OpenFreeMap dark style, recoloured to our palette.
- On top at all zooms: a dark label layer (CARTO dark_only_labels) so cities
  are readable, kept subtle.
- Verify every tile URL works before using it; if one fails, fall back to a
  working dark basemap. Small attribution at the bottom: NASA Black Marble /
  NASA GIBS, CARTO, OpenStreetMap contributors.
- Start view: all of Lithuania. Clicking an incident flies to it smoothly
  (the street basemap takes over as it zooms in).

## Colours (only these)
Background / panels: #070B14 page, panels #0C1322 at 92% opacity,
1px border #1C2638, 12px radius. Text #E8EDF5, secondary #8B97A8.
Status colours (the only saturated colours):
- normal truck: soft white dot #E8EDF5 at 70% — calm, not green
- regional interference: amber #E8B04B
- likely theft / emergency: coral #FF7A59 with soft glow (as on the website)
- device fault: grey #7D8794
- spoofing / position untrusted: violet #A78BFA
- anchor clean: mint #6EE7C5 diamond (as on the website)
No other colours. No gradients except soft glows around incidents.

## Typography
Display: Exo 2 (light/regular) — headings, big numbers, verdict line.
Body: IBM Plex Sans. Data (IDs, timestamps, distances): IBM Plex Mono.
(If the website team uses different fonts, swap these to match.)
Small uppercase labels with letter-spacing for section titles.

## Screen (1920x1080, no scrolling), floating over the full-bleed map
1. Top-left panel: "BubbleGrid" wordmark, "Baltic Freight · Dispatcher",
   live clock in mono (e.g. 02:12:30, 3 Nov), badge "SIMULATED FLEET DATA".
2. Top centre: filter chips like Google Maps — All · Needs attention ·
   Theft · Regional · Faults · Spoofing — with small counts.
3. Right panel: "NEEDS ATTENTION" list of Baltic Freight trucks (coral first,
   then violet, grey, amber), each row: colour dot, BF-07, place, minutes.
   Selecting one shows the INCIDENT CARD below the list:
   - verdict in Exo 2, large ("Likely theft")
   - thin left border in the status colour, confidence label (HIGH/MEDIUM/LOW)
   - one action sentence ("Call the driver and security now.")
   - "WHY WE THINK SO" — 3–4 short grey lines from the classifier reasons
   - bubble size in mono ("bubble ≈ 150 m")
4. Map layers:
   - trucks as small dots; problem trucks larger with a soft glow; coral ones
     pulse slowly. Baltic Freight trucks labelled (BF-07) in mono.
   - anchors as diamonds, coloured by status; clicking one opens a small popup
     with its 4 checks as lights: Galileo signature (OSNMA) · noise · clock ·
     GPS vs Galileo.
   - local bubble: dashed coral circle + label "About 150 m" (website style).
   - regional interference: large soft amber area, label "≈ 60 km".
   - spoofing zone: violet area with fine diagonal hatching, label
     "Positions untrusted".
5. Bottom centre: timeline 02:00–02:30 with Play/Pause (plays in ~20 s),
   tick marks where events start.
6. Bottom-left: small legend (5 statuses + anchor) and a toggle
   "Dispatcher view / Network view". Dispatcher view: other fleets as tiny faint
   dots, no labels. Network view: all trucks equal and all bubbles drawn.
7. Bottom-right: zoom +/−.
8. Footnote bottom: "Truck positions simulated. Regional area based on real
   interference over Lithuania, 3 Nov 2026."

## Not wanted
Streamlit look, white or light panels, purple-blue hero gradients,
glassmorphism blur, drop shadows, emojis, pill-shaped coloured buttons,
icons from random icon sets, fake percentages, lorem ipsum, any chrome not
listed above, animations other than the coral pulse and the playback.
