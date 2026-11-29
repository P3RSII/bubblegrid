# BubbleGrid pitch deck

Team Helix's 3-minute pitch for the CASSINI Hackathon (Challenge #1): six slides plus three backup slides.

![Slide 1](slides/slide-01.png)

## Open it

Download `bubblegrid-pitch.html` and `demo.mp4` into the same folder and open the HTML file in Chrome or Edge (or download the whole `presentation` folder: Code → Download ZIP). The demo video on slide 4 needs `demo.mp4` next to the HTML file; everything else is inside the HTML file. The satellite imagery and fonts load from the internet, so be online when you present. Offline, the slides still work but show a plain vector map instead of the imagery.

To present: press `F` for full screen, then use the arrow keys or a clicker to advance.

## Clicks

The speaker notes (in the file, one `<aside class="notes">` per slide) follow the master pitch script word for word and mark every click with `[click]`.

| Slide | Clicks | What happens |
| --- | --- | --- |
| 1 Hook | 1 | The map zooms to the truck stop and the truck goes silent. The questions appear on their own. |
| 2 Problem | 0 | |
| 3 Solution | 2 | It opens on the kilometers-wide case; each click moves to the next case. |
| 4 Demo | 0 | The video starts on its own 2 seconds after the slide opens. Do not click live. |
| 5 Business | 3 | |
| 6 Team + ask | 0 | |
| Thank you, B1, B2 | 0 | The "Thank you!" slide leads into the backup slides. |

That is 11 presses from slide 1 to slide 6.

## Slides as images

`slides/` holds one 1920×1080 PNG per slide, in its final state, for the PDF. To make them again after a change, run this on Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\export-slides.ps1
```

It needs Chrome or Edge and an internet connection, and takes about two minutes.

## Still to add

- QR codes on slides 4 and 6.
- Saba's role and the mentor quote on slide 6 (fill it in, or delete the box).

## Credits

Map data © OpenStreetMap contributors, Natural Earth. Imagery © NASA Black Marble, Esri, Maxar, Earthstar Geographics. Anchor costs from Mariam's BOM (DigiKey / Mouser prices).
