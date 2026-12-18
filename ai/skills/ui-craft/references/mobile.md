# Mobile and Launcher Craft

Reference guide for `ui-craft` on native mobile apps and launchers (Android / Jetpack Compose, iOS / SwiftUI / UIKit, React Native, Expo, Flutter). Load when the target project ships to phones or tablets.

## 1. Ergonomics and platform fit

- **Avoid a website in a phone**: Never put marketing heroes, footers, breadcrumb trails, hover-only controls, or centered desktop modals inside an app flow. Use native navigation stacks, bottom bars/tabs for top destinations (instead of a hamburger drawer for 3–5 core views), and platform sheets.
- **Preserve system gestures**: Keep predictive/swipe-back and home-bar gestures intact; never replace native navigation gestures with cramped hand-built back buttons that break edge swipes.
- **Thumb reach and targets**: Place frequent primary actions and navigation in the lower half of the screen. Ensure touch targets meet at least `44x44 pt` (iOS) / `48x48 dp` (Android), with spacing so destructive actions never sit right next to common taps.
- **Safe areas and keyboard**: Respect top cutouts/status bars and bottom gesture bars (`WindowInsets` / `SafeArea`). Ensure focused inputs stay above the soft keyboard with clear submit/dismiss actions and matching keyboard types.

## 2. Dynamic type, lists, and states

- **Dynamic text scaling**: Never clip labels or lock container heights to fixed pixels/dp when the user enlarges system font size; let rows grow or wrap cleanly.
- **Scroll performance**: Virtualize long lists (`LazyColumn`, `List`, `FlatList`/`FlashList`, `ListView.builder`) and avoid heavy shadows, blurs, or layout-property animations inside scrolling items.
- **Launcher and utility density**: High-frequency surfaces (launchers, quick-switchers, expense loggers) win on instant visual scanning, predictable spatial memory, and crisp state distinction (selected, active, disabled, offline) in dark mode without loud neon borders.
- **Verify on device/emulator**: Check screenshots in light and dark themes and at the largest system font scale. State explicitly when runtime/device verification could not run.

---

Adapted from `unslop-anything` by Erkam Yaman (MIT).
