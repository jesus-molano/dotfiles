# Visuals and Moments

Reference guide for `ui-craft` pass 8 (`Visuals`) and `design` moments.

## Core principles

- **One bright element over quiet chrome**: Put visual richness into one or two product moments (a live interactive preview, a high-craft chart, a product object, or a world-grounded hero scene) and keep navigation, cards, and borders calm.
- **Apps vs. landing pages**: Dashboards and daily tools rarely need generated illustrations; their craft comes from real data, crisp typography, custom product previews, or realistic coded objects (such as an overlay frame, receipt, or card). Reserve generated images for landing heroes, onboarding, empty states, or when explicitly requested.
- **Show the product**: On a landing hero, pair the scene (or split layout) with a coded, plausible preview of the real moment the headline promises—never a hand-drawn fake browser or labeled placeholder box.

## Visual styles that work vs. fail

- **Work well**:
  - *Painted or editorial scene*: Calm sky/landscape with open space reserved for the headline.
  - *Cinematic single-object photo*: One physical object from the product's world in directional studio/natural light on a clean field.
  - *Soft matte 3D*: Single object or small scene with tactile materials and soft shadow.
  - *Product object render*: Studio-lit physical artifact matching the exact page background color so edges blend without hard boxes.
  - *Light and optics / monochrome print*: Single physical light phenomenon on dark, or monochrome woodcut/engraving when the whole page shares paper-and-ink typography.
- **Fail**: Glossy blobs, glowing grids, holograms, floating cubes, neon brains, multi-subject busy collages, and prompts asking for "film grain" or "paper texture" (models bake checker artifacts; add subtle texture in code if needed).

## Image generation workflow

Before generating any image (for example via the built-in `image-generator` subagent or an external image MCP), **show the prompt, target dimensions/aspect ratio, and destination filename to the user and wait for confirmation**, since image generation can spend quota or money.

Build image prompts in seven parts:

1. **Subject**: One concrete, physical sentence tied to the product's `World`.
2. **Setting**: Simple environment with zero clutter.
3. **Light and palette**: Match the page background hex/tone and specify light direction.
4. **Style**: One coherent medium matching `Character`.
5. **Composition**: Specify where the subject sits so headline/UI has calm space (for full-bleed heroes, keep the text zone and lower edge calm).
6. **Exclusions**: No text, no letters, no logos, no UI, no watermarks.
7. **Format**: Aspect ratio at 2x display size; export WebP/AVIF with real `alt` text and fixed dimensions. Blend edges into the page background (`mask-image` or matching backdrop) instead of leaving a hard rectangle.

If the user skips image generation, build the product preview in code or leave a clean, correctly sized surface slot without placeholder text.

---

Adapted from `unslop` by Damir Sokolovsky (`@heydamir`, CC BY 4.0).
