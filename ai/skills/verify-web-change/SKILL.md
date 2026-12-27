---
name: verify-web-change
description: Verify a completed Next.js, Nuxt or Vue change with the repository's real scripts and focused browser checks. Use when invoked explicitly or from verification-before-completion; not to implement the change.
---

# Verify Web Change

1. Inspect instructions, diff, package manager, lockfile, workspace, scripts,
   and affected framework. Use existing check-only commands; never invent a
   package-manager command or run a rewriting formatter without authorization.
2. Run relevant lint, typecheck, targeted tests, build, and smoke checks from
   fastest to slowest. Expand scope when the changed boundary warrants it.
   For a follow-up edit, run only the checks that cover it; run the full
   suites and the build once at the end, as `verification-before-completion` says.
3. For interaction changes, check keyboard access, visible focus, logical order,
   focus restoration, and accessible name, role, and state. Flag high-on-sight
   blockers immediately: unlabeled controls, pointer-only controls, clipping or
   overlap at 320 px or 200% zoom, sticky bars covering focused inputs, meaning
   conveyed by color alone, and destructive actions without undo or confirmation.
4. For SSR, routing, or async state changes, test direct load, reload, and
   client navigation; inspect browser console and server logs. Confirm real
   loading, empty, error, and offline states (never pass a failed request shown
   as an empty state), and confirm existing routes, form fields, handlers, and
   `data-testid` hooks survive UI refactors. Use safe local or test data only.
5. Compare visual states and viewports with the Figma authority, accepted
   contract, or established local pattern. Do not invent content or aesthetics.
   Check new UI against existing components and their real usage: dialogs,
   typography, variants and tokens as applicable. Flag recreated primitives or
   CSS overrides that bypass a suitable supported component, citing its path
   and the compatibility evidence. Native markup is valid when it is the local
   convention or the existing abstraction is incompatible.
6. When inspecting a rendered page via Playwright or T3 Code's shared
   `preview_*` browser (when browser work was requested), you can inject
   `scripts/dom-probe.js` (read-only) and call `window.unslopProbe()` in one
   pass to measure accessible names, target sizes, contrast, clipping, and
   horizontal overflow. Treat every probe hit as a lead to verify on screen.
7. Measure before and after when the change plausibly affects performance.

Report commands and observations actually completed, plus every unverified
surface. This skill validates; it does not create a completion claim by itself.
