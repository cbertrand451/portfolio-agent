---
name: pixel-art-interaction
description: Add accessible hover and focus animations, click states, pointer tracking and restrained procedural atmosphere to interactive pixel-art portfolio scenes.
---

# Pixel art interaction

Read [the runtime contract](../../../docs/pixel-capabilities.md). Use a v2 project
scene with `--world FILE`; legacy project scenes and reader pages remain script-free.
The world runtime is repository-owned JavaScript authorized by CSP hash and SRI.
Never embed downloaded scripts, inline handlers, eval, arbitrary URLs or executable
content from recipes. Runtime changes require updated canonical package verification.

Select interactions that reinforce the setting: a lamp changes lighting, tea steam
responds to hover/focus, foreground objects shift subtly with the mouse, dust gives
depth. Use `still`, `hover`, `ambient` and `toggle` layer behaviors; horizontal
sprite atlases define the visual states. Layer order is painter order. Use modest
frame counts and parallax values. The visitor must be able to read immediately.

Keep semantic links and plain navigation alternatives. Existing hotspots remain
source/draft-bound in a normalized 320x200 coordinate system; check them against
the chosen illustration instead of assuming automatic placement matches new art.
Click controls are native buttons with pressed states. Hover must have a focus
equivalent. Touch users need the same useful destinations; no pointer-only content.
Reduced motion stops animation, pointer displacement and procedural movement;
the pause control stops atmosphere. Coarse pointers do not track motion.

Run `validate-project-scene` to exercise keyboard/touch lighting, hover state,
pointer response, procedural motion and pause/reduced-motion behavior. Inspect
state screenshots and check actual pixels change. For new behaviors add meaningful
Playwright outcome checks, not only class-name assertions. Update wheel resources
and test CI when adding a runtime asset. Record limitations in the evaluation.
