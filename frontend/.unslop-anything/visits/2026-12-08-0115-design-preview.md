# unslop-anything review: /design-preview (P0 design system preview)

Scope: 4 preview routes (system, issuer assets + listing wizard, issuer offering, investor property page). Desktop 1440x900.

Before: the current app uses a warm cream background (#F4F1EA), bronze accent, Playfair serif accents, a film-grain overlay,
and uppercase tracked monospace stat labels: the most common generated look (tells.md: cream+serif, mono labels, caps eyebrows).

New system ("Sổ cái"): cool paper #EEF1F4, ink #142030, jade #0D6A5B for money/actions, rose #B0305A reserved for legal
artefacts (GCN, parcel ids). IBM Plex Sans + Plex Sans Condensed (figures/headings). Signature: lifecycle track and the
cap bar with a soft-cap tick.

Detector: `detect.js src/app/design-preview src/components/ds --platform web` → 0 findings.

Own read, fixed in this pass:
- Cap bar labels collided in the 380px buy panel → moved soft/hard cap figures to a legend row under the bar.
- Floor-plan caption covered the balcony label → moved to top-right.
- Subscription table cells wrapped timestamps → nowrap on time column.

Not checked: 375/768 widths (desktop-first brief; shell is not responsive yet), dark mode, 200% zoom, screen reader pass,
fresh-eyes sub-agent look (no sub-agent available in this run), performance (not profiled).

Score (estimated): generated-look 8/10 → clean; task clarity 8/10.
