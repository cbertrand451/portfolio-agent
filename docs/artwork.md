# Phase 8b: artwork and preservation

Major titles and hero/card lettering belong to the pixel-art layer. Descriptions,
subheaders and supporting copy use normal readable fonts. This user-requested rule
is part of the shared style and generation contracts. The workshop now uses original
pixel-letter geometry for its main heading, backed by semantic HTML heading text.

The local artwork library preserves original bytes, attribution and revisions.
Only a deterministic mock generator is enabled. Nothing is uploaded, approved,
committed or published by these artwork commands.

## Import original artwork

Run from the inner repository folder. Install the optional image decoder:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[artwork]'
.\.venv\Scripts\python.exe -m portfolio_agent artwork-import --library portfolio-art --project demo/workshop --key workshop-title --role hero_title --file C:\Art\workshop-title.png --creator "Your name" --alt "The workshop" --license custom --license-note "Original artwork; permitted for my portfolio."
.\.venv\Scripts\python.exe -m portfolio_agent artwork-list --library portfolio-art
```

Use a dedicated library directory; a nonempty unrelated directory is rejected.
Project labels bind artwork to a repository-shaped identity, without verifying
GitHub ownership. Supported roles are `hero_title`, `hero_scene` and `reference`.
Alternative text is required. For title artwork, supply the actual title words in
`--alt` (up to 100 characters); these become the accessible heading.

PNG and JPEG imports are decoded and verified, then stored byte for byte. Sources
are never resized, recolored, recompressed or overwritten. Limits are 1 MiB per
image and 2048 pixels per edge. Animated files and non-normal EXIF orientation are
rejected; export a suitable static file before import. Custom SVG imports are not
supported yet. The bundled SVG assets come from trusted renderer code.

Creator/license declarations are required; `custom` licenses require a note.
Optional `--source-url https://...` records attribution without fetching the URL.
These declarations are user-provided, not independent license verification. Image
inspection uses the optional [Pillow decoder](https://pillow.readthedocs.io/en/stable/reference/Image.html).

## Preserve and replace

`library.json` is a bounded, readable index; `blobs/` stores originals under their
content hashes. Records preserve project, role, creator, license, alternative text,
dimensions, byte hash and metadata identity. Everything remains `unreviewed_artwork`.
Up to 64 named slots retain sixteen revisions each, including all old originals.

Identical imports are idempotent. Changed bytes or attribution require the current
**record ID**, not its file hash:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent artwork-import --library portfolio-art --project demo/workshop --key workshop-title --role hero_title --file C:\Art\workshop-title-v2.png --creator "Your name" --alt "The workshop" --license custom --license-note "Original artwork; permitted for my portfolio." --replace-id CURRENT_RECORD_ID
```

This appends a revision and changes the active pointer. It never rewrites or deletes
the old original. Wrong/stale IDs fail. A generator follows the same replacement
rule; give proposals another key to keep them beside manual artwork. Automatic
scene selection prefers user-created assets over generated candidates. Multiple
candidates require an explicit choice.

Writes use an exclusive `.asset-lock`, immutable blobs and atomic index replacement.
An interrupted save preserves the active index and may leave unreferenced blobs.
Nothing is automatically deleted. If a crash leaves a stale lock, confirm no command
is running before removing it. Do not hand-edit the index during a command.

Libraries are separate from task state and reject `--state`/`--shared`. No database
migration occurs. To version your own library, explicitly add its index and originals
to your chosen repository; the importer does not send images to GitHub itself.

## Build a preview

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent scene-demo --asset-library portfolio-art --project demo/workshop --output .portfolio-agent/my-workshop-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-scene .portfolio-agent/my-workshop-v1
```

Use `--title-asset KEY_OR_ID` and `--scene-asset KEY_OR_ID` for explicit selection.
IDs pin revisions; keys select the current revision. Explicit selection can preview
a generated alternative without modifying manual originals.

Custom room art must be 320×200, 640×400 or 960×600. Its bytes are unchanged. Since
arbitrary art has no verified object/lighting coordinates, it uses plain navigation
and omits the workshop hotspots and lamp overlay. Project-specific bindings follow
in Phase 8c. Title artwork retains the scene's semantic heading and readable copy.

`--reference-assets KEY_OR_ID ...` adds visual references. References associated with
selected generated artwork are also collected, up to eight distinct references.
Corrupt, missing, cross-project or over-budget references fail before output is
created. The package freezes copies and provenance in `artwork.json`; later library
edits do not change an existing preview.

New contracts are `pixel-scene-preview-v2`, `pixel-world-tokens-v2` and
`pixel-art-direction-v2`. Default packages have 28 files; images extend the strict
allowlist, bounded to 8 MiB total and 1 MiB per original. Old 8a packages remain
verifiable/previewable; rebuild for the current title policy and browser checks.

## Test the generation interface without AI

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent artwork-generate --library portfolio-art-demo --project demo/workshop --key reference --role reference --prompt "Illustrative palette reference"
.\.venv\Scripts\python.exe -m portfolio_agent artwork-generate --library portfolio-art-demo --project demo/workshop --key title --role hero_title --prompt "Illustrative title proposal" --references reference
.\.venv\Scripts\python.exe -m portfolio_agent scene-demo --asset-library portfolio-art-demo --output .portfolio-agent/generated-art-demo-v1
```

The mock title reads “MOCK ART”; other output is a geometric placeholder. The mock
does not interpret prompts or reproduce reference pixels and is not an image model.
Records save the provider identity, complete frozen request, request hash, exact
style-token payload and immutable reference IDs. The typed `ArtworkProvider`
interface accepts that request and bounded reference bytes. No external backend,
paid API, credentials or model download is selected. A real backend still needs
explicit qualification against the project's zero-recurring-cost constraint.

References can be unreviewed; using them grants no ownership or publication rights.
Keep provenance and permission declarations accurate. Human visual review decides
whether imported artwork matches the intended aesthetic.

`verify-scene`, `preview-scene` and `validate-scene` support the new packages. Pillow
is needed for raster verification; Playwright is needed only for browser checks.
Scene reports use `pixel-scene-frontend-validation-v2`. They check loaded assets,
scaling, keyboard navigation and either workshop controls or plain custom-art links.
The CI frontend artifact includes both default lettering and a mock PNG-title preview.

Phase 11 adds [scoped feedback briefs](feedback-and-updates.md) through the optional
`artwork-generate --style-brief FILE` argument. New version-2 requests freeze that
brief; version-1 requests retain their original hashes. Rejected reference IDs are
checked, while natural-language aesthetic preferences remain provider input. The
mock still produces placeholder pixels. Current content/design receipts and
publication gates remain separate from these unreviewed artwork records.
