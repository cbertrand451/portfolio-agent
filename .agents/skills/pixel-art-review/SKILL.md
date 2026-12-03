---
name: pixel-art-review
description: Evaluate pixel-art portfolio scenes with Playwright screenshots and interaction evidence, then refine original assets and composition through a bounded review loop.
---

# Pixel art review

Read [the evidence and refinement workflow](../../../docs/pixel-capabilities.md).
Keep separate findings for functionality, visual craft and user taste. Automated
browser success is not aesthetic approval. Reviews are proposals until the user
records the existing digest-bound design decision.

Run `validate-project-scene PACKAGE --output NEW_CHECKS` to capture mobile/desktop
and world interaction states. Open the screenshots, including lit/reduced/paused
states, at actual display size. Inspect original PNGs at 1x too. Do not claim to
have visually inspected an image merely because a browser test passed.

Evaluate the frozen brief and selected references: silhouette/cluster quality,
palette/material ramps, coherent light and cast shadows, dimensional hero lettering,
composition and depth, restraint of motion, readable body text, mobile hierarchy,
hotspot alignment, preservation of user art and consistent craft across projects.
Describe visible evidence with screenshot paths. Avoid invented numerical quality
scores or implying that color counts measure artistic success.

Use this loop for up to three rounds per review objective:

1. Generate/build a new immutable candidate from the source recipe.
2. Run browser capture and inspect the evidence. Failures remain failures.
3. Write a `PixelEvaluation` JSON with the exact package hash, validation-report
   hash, specific findings, visual inspection statement and disposition.
4. Use `pixel-evaluate` to bind the evaluation to the verified package/screenshots.
5. If revision is needed, change the recipe/source renderer for the largest supported
   finding, then use `pixel-refine` with the previous evaluation to build and capture
   the next round. Reopen its images and compare. Preserve every prior package.

Stop when the brief is met, the third round is evaluated, a technical blocker
prevents evidence, or the remaining choice requires user taste. Report unresolved
findings honestly. Record transferable preferences as unreviewed visual-memory
proposals; record explicit user feedback through the existing feedback commands.
Never silently accept references, replace manual art or publish a reviewed package.
