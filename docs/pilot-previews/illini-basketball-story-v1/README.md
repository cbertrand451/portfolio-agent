# Illini basketball: story proposal

This replaces the desk-based visual direction with a UIUC basketball journey.
Open `index.html` for the story or `card.html` for the collectible card. Both use
the same source-derived Illini palette and dimensional title geometry.

For a checked loopback preview, run from the application repository:

```powershell
.\.venv\Scripts\python.exe scripts/illini_story/build.py docs/pilot-previews/illini-basketball-story-v1 --serve
```

The server prints its local URL and expires after two hours. The static page loads
no external scripts, fonts or images. Follow the bounce, open the collection notes
and profile cards, tap the hometown marker, and try pause or system reduced motion.

The source dashboard repository was read only. `design-brief.json` records its
pinned revision, palette evidence, font attribution and factual boundaries.
`recipes.json` preserves original editable pixel recipes; `artwork-provenance.json`
binds generated layers to the local artwork library. `build-source/` freezes the
authored builder and frontend used for this candidate. Native tooling dependencies
are described in `build-source/README.md`.

`study-receipt.json` binds exact build bytes. `checks/validation-report.json` binds
the final browser evidence at 320, 390, 768 and 1280 pixels. `evaluation.json`
distinguishes functionality, visual craft and human taste. Browser success is not
design approval. Font license: `assets/OFL.txt`.

The exact previously approved factual wording is preserved separately in
`approved-wording.json`; new story bridges remain proposals. This is a standalone
editorial study, not an approved machine draft or canonical production package.
Design review, any requested refinement, production integration and publication
remain separate. The live portfolio and basketball dashboard were not changed.
