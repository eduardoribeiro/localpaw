# Brand assets

Status: **draft, not adopted** (2026-12-04). Nothing here replaces a shipped asset.

## `mark-draft.svg`

A pictorial mark with no text: a white paw print inside a house, on the project's accent blue (`#03A9F4`,
from [DESIGN.md](../../DESIGN.md)). The paw says the pet, the house says home and local, and together they
suit the name LocalPaw. It stays legible down to 24 px, so it works as a favicon.

The house is a generic shape. The Home Assistant name and logo belong to the Open Home Foundation, and this
mark is meant to sit beside Home Assistant, not to look like its own logo. Before adopting any closer
resemblance, read their brand guidelines.

### Variants

| File | Use |
|---|---|
| `mark-draft.svg` | Blue house, white paw. The default, on light or neutral backgrounds. |
| `mark-draft-white.svg` | White house with the paw **cut out**, so the background shows through it. For dark or blue backgrounds, a coloured header, or a favicon on a dark tab bar. |

The paw in the white version is a real cut-out (an SVG mask), not a painted colour, so it takes on whatever
is behind the mark. Keep the mask when editing it, and export PNGs with a transparent background.
Some very old SVG renderers ignore masks; any PNG export is unaffected.

### What adopting it would involve

| Asset | Today | Change |
|---|---|---|
| `addon/icon.png` | 256×256, dog's head | export from the SVG at 256×256 |
| `addon/logo.png` | 512×512, dog's head | export at 512×512 |
| `addon/petkit_local/web/static/logo.svg` | dog's head, no text | replace with the SVG |
| `website/assets/logo.svg` | same file | replace with the SVG |
| Website header wordmark | HTML text beside the logo | changes with the public name |

The existing mark is a dog's head, so adopting this one is a visible identity change. Use it only with the
user-facing rename, so people see one change, not two.

### Open design questions

- A single-ink version for print and embossing (the white version covers dark backgrounds).
- Whether the paw should stay a generic print or be given a detail (a heart in the pad, say); the plain one
  is the safest at small sizes.
- Whether the house outline should be the full shape or only a roof line.
