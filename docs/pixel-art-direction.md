# Pixel-art direction — December 1, 2026

This records the user's requested visual direction, not approval of an existing
scene or a claim that the renderer already achieves it. It refines Design 1 in
the [master specification](master-specification.md).

The user will finish the agent's functionality first, then build and refine the
main `cbertrand451.github.io` website in a separate project. That finished website
will establish the shared design language for project pages. Preserve the pixel-art
feedback and references below while keeping current layouts/styles provisional
and replaceable; defer final visual polish until the main-site reference exists.

The finished project pages are subpages of `cbertrand451.github.io`, linked from
its gallery cards and sharing its deployment. The separate homepage coding project
establishes their visual reference; it is not a separate production hosting plan.

## Visual target

- Use finer, smaller visible pixels with deliberate crisp edges and pixel clusters.
  Increasing image dimensions alone does not create the desired detail.
- Build detail through layered objects, material texture, highlights, midtones,
  cast shadows and foreground/background depth. Preserve readable silhouettes.
- Keep the result clearly pixel art, including at the intended desktop and mobile
  display sizes. Avoid blurred enlargement or smooth illustration with a pixel filter.
- Give every project a distinct cover or landing composition. Vary layout, subject,
  setting and mood to fit the actual project rather than repeating one room.
- Maintain a comparable level of detail, shading and visual finish across projects.
  Consistency does not require identical palettes or identical compositions.
- Cozy and simple is not the universal theme. Bold, energetic, technical,
  atmospheric and dramatic treatments are also appropriate.

## Supplied references

The images are preserved as visual references only, not production assets or
authorization to reproduce their branding, artwork, copy or page contents.

1. [Detailed street scene](design-references/01-detailed-street.png): layered
   architecture, small environmental details, material variation, believable
   lighting and a populated composition. Use as a detail/depth reference while
   retaining clearly visible pixel construction in original work.
2. [Food landing page](design-references/02-food-landing.png): isolated shaded
   pixel objects, an asymmetric composition and clear separation of artwork,
   title, supporting text and controls. Its exact pixel scale is not a universal rule.
3. [Landscape landing page](design-references/03-landscape-landing.png): fine
   environmental pixels, layered scenery, nuanced color shading and generous
   space for readable page content beside the artwork.
4. [Launch Week hero](design-references/04-launch-week-hero.png): primary reference
   for a possible hero/card title treatment. Large custom pixel lettering has
   dimensional extrusion, strong silhouettes, shaded faces and patterned texture;
   the surrounding scene supports the title with layered pixel details and
   dithered color transitions. Adapt these principles to original project titles;
   neither the purple palette nor the words "LAUNCH WEEK" are required.
5. [Collectible pixel cards](design-references/05-collectible-cards.png): primary
   reference for the individual gallery-card format. Use upright, framed cards
   with layered pixel borders, shaded edges and project-specific illustrated
   backgrounds. Place a large project title in the central focal area occupied
   by the characters in this reference. Place the smaller description either in
   a bottom panel within the card or directly underneath it. The characters,
   combat statistics, hearts and game labels are not requested portfolio content.

## Gallery-card composition clarification

Gallery cards should read as collectible pixel-art cards, not ordinary rectangular
website tiles with a small title above a thumbnail. The centered project title is
the main visual subject. Different project backgrounds and palettes should share
coherent frame proportions, detail density and shading quality. Keep semantic
title text and readable descriptions, including when the visible title is artwork.

Both description placements (inside the bottom of the card and below the whole
card) are desired design options. The existing Phase 9a poster/horizontal layouts
are functional placeholders; they do not implement or approve this final art
direction. Final styling still follows the separately refined main portfolio.

## Cover and title treatment

### Shared font and individual project identities (December 3, 2026)

The user selected **Pixelify Sans**, as displayed in the Illini basketball story,
as the normal font for all project pages. Use it for body copy, buttons and
supporting text while preserving semantic HTML, contrast and readable sizes.
This explicitly replaces the earlier normal-font guidance. Keep dimensional
custom hero lettering where appropriate. Bundle the font and its OFL license;
the approved font bytes are retained in the Illini story assets.

Share typography and comparable pixel-art craft across projects. Choose each
project's format, subject, interactions and components individually. The dribbling
basketball player, arena, jersey profiles and court trail belong to this Illini
project. They are not a universal page template. Other projects may have no trail,
or may use a trail with an entirely different metaphor and format.

The user praised this pilot's overall layout and all current motion, requesting
only cleaner basketball surrounds, improved legs/non-dribbling arm, an exact
`by Colin Bertrand` hero byline and earlier access to the Streamlit app. Retain
the established movement timing while refining the artwork. This feedback is
specific design direction, not permission to publish or approval of new assets.

The cover is a project's opening visual composition, distinct from the planned
gallery-card package. It can be a full scene, a title-led poster or an arrangement
of illustrated project objects. Layouts may differ across projects.

Hero titles should support the dimensional illustrated treatment of reference 4,
rather than relying only on a basic pixel font. Supporting descriptions,
subheaders and body copy retain normal readable typography. Preserve semantic
headings and text alternatives for illustrated titles.

## Review criteria and implementation boundary

### Latest user direction: subject-led storytelling (December 2, 2026)

This direction takes precedence over earlier examples of ordinary body typography,
desk-based scenes and conventional page sections. The user wants a human-focused
story, a large illustrated hero and pixel artwork throughout the experience.
Supporting typography should also feel pixelated while remaining readable and
semantic. Retain the dimensional title treatment; give it space rather than
placing ordinary lettering immediately beside it.

Choose themes from the actual subject of each project. "Dashboard" describes a
presentation format; it is not the subject of this basketball project. First
inspect colors already defined in the source repository. Use artistic judgment
when no source colors exist. Avoid a universal cozy mood or generic technical
workbench, conventional navigation at the top right, and one pixel picture above
an otherwise static standard website.

The Illini pilot should center UIUC and Illinois basketball. Its pinned source
`57ac4bf8d470699b46ad964e75baedcd0519608c` defines `#FF5F05` orange and `#13294b`
navy in `colors/theme.json`, with `#1d58a7`, `#FCB316` and `#707372` accents.
Use those as the palette anchors and derived shades for materials and lighting.

The user explicitly suggested a pixel basketball player dribbling along a path
through gathering data, preparing records and building player profiles. A
decorative player is authorized for this project. Include useful moving pixel
components throughout, with touch and keyboard controls, pause and reduced-motion
support. Reading must stay available without game objectives. Previously approved
facts remain approved; new story bridges and the redesigned art still await review.

The source basketball dashboard repository remains read only. Standalone local
design studies do not imply canonical package integration, design approval or
permission to publish a live page.

Review representative covers at their actual display sizes before expanding the
style across all projects. Check pixel clarity, detail density, light/shadow
coherence, material treatment, title legibility and mobile composition. Confirm
that visually different covers still share a comparable level of craft.

The current simple workshop, terminal/notebook/configuration scenes and mock
artwork generator remain prototypes. They do not establish the final detail
ceiling, a universal cozy theme or an approved final art style. Achieving this
direction will require richer original assets and cover compositions; the existing
renderer does not gain those capabilities from this documentation update.

The supplied examples establish direction. Exact generated packages still require
their existing content and design review; reference acceptance grants no
publication approval.
