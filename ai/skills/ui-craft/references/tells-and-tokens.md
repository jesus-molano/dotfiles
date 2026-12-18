# Tells, Fix Ladder, and Tokens

Reference guide for `ui-craft`. Load during `audit`, `polish`, or `design` when checking specific tells or picking starter values.

## 1. Old AI slop vs. the new AI default

Check both: removing purple gradients only to land on untouched gray cards is still generic.

- **Old default**: Purple-to-blue/pink gradients, gradient text, colored glows/shadows, blurred background blobs, neon borders, sparkle (`✨`) AI badges, emojis as nav/card icons, `animate-pulse` on static items, greeting headers (`Welcome back! 👋`), hype copy (*supercharge, seamless, unlock, revolutionize*).
- **New calm AI default**: Inter or Geist everywhere with zero brand tint; zinc/slate surfaces with identical `rounded-lg border shadow-sm` cards; `text-muted-foreground` subtitle under every heading; `Badge` pills and colored status dots next to every label; 3 equal feature cards numbered `01`/`02`/`03` or a generic 2-column bento grid; tracked uppercase eyebrows (`OVERVIEW`, `RECENT ACTIVITY`) above headings; icon-in-tinted-square on every row; `Learn more →` and middle-dot metadata (`Design · Engineering · Product`).
- **Truth & UX tells**: Failed network requests rendered as `"No items yet"`; invented customer counts (`"Trusted by 10,000+ teams"`); stock/random-avatar testimonials; static `"New"` badges; clickable `<div>` without keyboard semantics; removed focus rings; `user-scalable=no`; `transition-all` and `hover:scale` on cards.

## 2. Fix-cost ladder

Apply the cheapest fix that solves the problem cleanly:

1. Delete redundant containers, borders, badges, captions, or copy.
2. Replace custom div/JS widgets with native HTML/platform controls (`<button>`, `<a href>`, `<dialog>`, `<details>`, `popover`, `<select>`, native sheets/tabs).
3. Reuse an existing project token or component.
4. Correct a spacing, contrast, or layout value.
5. Add a new token or wrapper only when rungs 1–4 cannot express the requirement.

## 3. Starter neutral ramps

Tint surfaces subtly toward the product's world. In apps and dashboards, keep backgrounds near-neutral so content carries the color; reserve stronger world tinting for landing pages.

### Dark

| Role | Graphite | Warm | Ink |
| --- | --- | --- | --- |
| Page background | `#0e0e10` | `#12100e` | `#0b0e14` |
| Raised surface / card | `#161619` | `#1b1814` | `#121722` |
| Active row / input | `#1e1e22` | `#24201a` | `#1a2130` |
| Hairline border | `#ffffff` at 7–10% | `#f5efe6` at 7–10% | `#eef2ff` at 7–10% |
| Primary text | `#f2f2f3` | `#f5efe6` | `#eef0f5` |
| Secondary text | `#a1a1a6` | `#aaa398` | `#a3a9b8` |
| Muted text and icons | `#85858b` | `#8a847a` | `#7a8296` |

### Light

| Role | Graphite | Warm | Ink |
| --- | --- | --- | --- |
| Page background | `#fafafa` | `#f7f4ee` | `#f5f7fa` |
| Card | `#ffffff` | `#fdfbf7` | `#ffffff` |
| Raised / active | `#f4f4f5` | `#efe9df` | `#eceff4` |
| Hairline border | primary at 8% | primary at 8% | primary at 8% |
| Primary text | `#171717` | `#1f1b16` | `#111827` |
| Secondary text | `#525252` | `#5e554a` | `#4b5565` |
| Muted text and icons | `#737373` | `#7b7266` | `#6b7487` |

Muted text still targets ~4.5:1 for captions and metadata.

## 4. Type, radius, and motion tokens

- **Type families by character** (pick one interface family + optional mono/display partner):
  - *Precise / technical / calm*: Geist, Inter, IBM Plex Sans + Geist Mono / IBM Plex Mono / JetBrains Mono.
  - *Warm / human*: Instrument Sans, DM Sans, Figtree + Instrument Serif or Newsreader (large hero display only).
  - *Editorial / crafted*: Instrument Sans or Inter + Newsreader / Fraunces (display only).
  - *Playful / bold*: Space Grotesk, Bricolage Grotesque + mono for labels.
- **Scale & hierarchy**: Weights `400` and `500` (`600` rarely, avoid `700–900` headings). Use `tabular-nums` on figures, deltas, and tables. Never use negative tracking below `16px`.
- **Nested radius**: `inner = outer - padding` (minimum `4px`). Keycaps/tags `4–6px`, controls/inputs `8–10px`, cards `12–16px`, panels/windows `14–20px`.
- **Motion**: Single curve `cubic-bezier(0.22, 1, 0.36, 1)`. Feedback `120–180ms`, menus/popovers `160–220ms`, entrances/sheets `300–500ms` (rise `6–12px`, press scale `0.97–0.98`, stagger `40–60ms` up to 6 items). Transition `color`, `background-color`, `border-color`, `opacity`, and `transform` only.

---

Adapted from `unslop` by Damir Sokolovsky (`@heydamir`, CC BY 4.0) and `unslop-anything` by Erkam Yaman (MIT).
