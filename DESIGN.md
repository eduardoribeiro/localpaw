# LocalPaw design direction

This document captures the visual language of the LocalPaw website and guides the planned application UI revamp. The goal is a warm, calm and capable home for pet care: approachable enough for everyday use and precise enough for device management. The website is the visual reference; the application should adapt these principles to a denser, functional interface rather than copy a marketing page.

## Character

- **Human and home-centered:** lead with the pet and the task, using natural imagery and clear language.
- **Calm and spacious:** generous whitespace, clear groupings, few competing accents, and restrained decoration.
- **Practical and transparent:** show real capabilities and device states, identify unknown data, and distinguish illustrations from actual interface or device images.
- **Consistent across contexts:** preserve the same identity in the public website, standalone server and Home Assistant experience while respecting the host theme.

## Color and themes

The shared accent is Home Assistant blue (**#03A9F4**), used for focus, dots and highlights. Bright blue is not text-safe, so links, labels and filled buttons use **#006E9D** (dark mode **#5CC8F5**). Every colour role reads Home Assistant's theme variables first and falls back to a LocalPaw value: `--primary-color`, `--primary-text-color`, `--secondary-text-color`, `--primary-background-color`, `--secondary-background-color`, `--card-background-color`, `--divider-color`, `--success-color`, `--warning-color`, `--error-color`, `--info-color`, `--disabled-color`. The panel follows the host's theme; it does not copy Home Assistant's rounded look.

Light is the default and dark is an independently chosen set (not an inversion). Status colours carry state, never brand, and are always paired with a word or an icon. AA contrast, a visible focus ring and clear disabled and error states hold in both modes. The token table is `docs/design/SYSTEM.md`; ADR-0018 records the decision.

## Typography and layout

Use Inter if installed, then the system sans-serif stack; no font is fetched. Headings are weight 650. The website's occasional Georgia-style italic word is a website device and is not used in the panel. The application should prioritize readable labels and values over decorative typography.

Use a centered content width, a consistent spacing scale, subtle borders, modest corner radii and responsive layouts. The website uses generous section spacing and three-column cards that stack on smaller screens. For the application, allow a comfortable information density, preserve touch targets and avoid horizontal overflow. Group actions by intent and reveal advanced settings progressively.

## Components and interaction

- **Navigation:** real tabs (an underline on the active one, arrow keys, one tab stop per list); a left menu in Settings; a bottom bar on phones. Never buttons posing as tabs. Icons are Material Design Icons, never emoji.
- **One experience across manufacturers:** a device's card, drawer, feeding plan, history and command receipts are rendered from its capabilities. The brand is a label, never a separate layout.
- **Cards:** clear title, concise supporting text, meaningful state and consistent spacing. A card should express one concept; avoid turning every field into a separate card.
- **Buttons:** one prominent primary action per context; secondary actions are visually quieter. Destructive operations are explicit and use appropriate confirmation only when warranted.
- **Device states:** distinguish unavailable, unknown, offline and actual zero/off values. Do not invent status from absent telemetry. Include recency and source when they help explain a value.
- **Lists and history:** make time, device, outcome and relevant details easy to scan; preserve raw/debug details behind a deliberate disclosure.
- **Accessibility:** semantic headings and controls, keyboard-operable tabs and menus, visible focus, labels independent of placeholders, reduced-motion support and text alternatives for imagery.

## Imagery and identity

Use the existing LocalPaw logo consistently and give it clear space. Photography should feel natural, bright and lived-in, featuring pets and home environments without presenting a generic device as a specific PetKit product. Mark illustrative images where appropriate. Avoid invented metrics and claims about unsupported devices or features.

## Applying this to the UI

The concept is direction, not code: its tokens, copy, layout and behaviour are the contract, while the panel keeps its own modules, API contracts and `data-action` hooks. The build stages and the component rules are in [docs/design/SYSTEM.md](docs/design/SYSTEM.md); the decision is [ADR-0018](docs/adr/0018-panel-design-system.md).
