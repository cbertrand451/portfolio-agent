# Pixel-art tool evaluation — December 2, 2026

This records a static source/license review before integration. No upstream code
was executed or installed, no dependency vulnerability scan was performed, and
published artwork benchmarks were not independently reproduced. Findings are tied
to these inspected Git tree revisions; recheck changed source before adoption.

| Source | Inspected revision | Decision |
| --- | --- | --- |
| [junyudev/pixel-art](https://github.com/junyudev/pixel-art) | `2ace363d12fb5109e0e4cae514d0aca61fba72ac` | Technique reference; no wholesale import |
| [Ori-Replication/astra-pixel-art-skill](https://github.com/Ori-Replication/astra-pixel-art-skill) | `9525102fedb50e8bd567ad764a8b7e13ce046aa2` | Optional drawing-workspace candidate, not installed |
| [C0wRat/aseprite-mcp](https://github.com/C0wRat/aseprite-mcp) | `fc94ab90924381e2e3dc26a5ec8b882e82854011` | Defer: no license found; optional only after clarification |
| [letsagents/aseprite-mcp](https://github.com/letsagents/aseprite-mcp) | `4233d5dd8c1be59a74ec56400d7e8f3b04075f65` | Optional local adapter candidate, not installed |
| [abagames/agentic-gamedev-skills](https://github.com/abagames/agentic-gamedev-skills) | `212c4533c528dec29b65ace90fa27ed5d184f086` | Adapt evidence/refinement ideas, not game engine workflows |

## Implementation, licensing and dependencies

Junyu uses small textual pixel grids, larger constructed figures, and optional
image-model concepts. Its skill needs Python, Pillow, NumPy and SciPy. The code
is MIT, but the [license](https://github.com/junyudev/pixel-art/blob/2ace363d12fb5109e0e4cae514d0aca61fba72ac/LICENSE)
excludes Eastward sprites and style data; bundled fonts have separate OFL notices.
Exact palettes and native-grid inspection are useful techniques. Its reported
sprite benchmark does not qualify portfolio scene quality. Generated construction
programs would require isolated execution, so the default renderer uses data instead.

Astra uses standard-library Python canvases, layers, PNG encoding, path drawing
and replayable sessions. Pillow is optional for some imports. Engine code is MIT;
5x7 font material has MIT attribution and Fusion bitmap tables carry OFL notices
in [THIRD_PARTY_NOTICES.md](https://github.com/Ori-Replication/astra-pixel-art-skill/blob/9525102fedb50e8bd567ad764a8b7e13ce046aa2/THIRD_PARTY_NOTICES.md).
It is compatible with headless work and offers a useful interactive drawing model.
However, [session replay](https://github.com/Ori-Replication/astra-pixel-art-skill/blob/9525102fedb50e8bd567ad764a8b7e13ce046aa2/skills/astra-pixel-art/scripts/astra_pixelart/session.py)
runs Python snippets and repeats their side effects. Its workspace naming checks
are not a Python execution sandbox. Do not replay sessions from references or
untrusted sources. Native exports do not by themselves establish artistic quality.

C0wRat uses Node 20+, a bundled TypeScript MCP server and Lua operations in Aseprite
1.3+. Its build dependencies include MCP SDK, Zod, esbuild and TypeScript. No
license file or package license declaration was found in the inspected tree.
The bridge exposes sprite/layer/frame/tilemap/PNG/GIF/sheet operations, with an
arbitrary Lua tool disabled by default. It has subprocess timeouts, but captures
output without a byte limit. Its
[workspace resolver](https://github.com/C0wRat/aseprite-mcp/blob/fc94ab90924381e2e3dc26a5ec8b882e82854011/src/workspace.ts)
checks paths lexically, so additional symlink/reparse-point handling is needed.
Example exports demonstrate capabilities, not autonomous scene quality.

Letsagents is MIT and uses Node 20+, TypeScript, Zod and the MCP server package.
Its 76 tools generate Lua and drive Aseprite headlessly. Features cover drawing,
layers, frames, palettes, tilemaps, transforms, tweens and export. Tests mostly
exercise emitted Lua/mock runners, not actual Aseprite output. It accepts absolute
output paths, with no confined output directory. Its
[script tool](https://github.com/letsagents/aseprite-mcp/blob/4233d5dd8c1be59a74ec56400d7e8f3b04075f65/src/tools/script.ts)
exposes arbitrary Lua. The subprocess runner uses timeouts and argument arrays,
but accumulates stdout/stderr without byte bounds. Do not expose this broad tool
surface to an unattended worker with repository credentials.

Abagames is MIT and provides visual direction, screenshot debugging and bounded
refinement practices. Its
[dot-asset workflow](https://github.com/abagames/agentic-gamedev-skills/blob/212c4533c528dec29b65ace90fa27ed5d184f086/.agents/skills/generating-dot-assets/SKILL.md)
needs image generation, Node and ImageMagick; its smoke harness uses JS Playwright
and random input. The conversion scripts use argument arrays rather than a shell,
but do not provide our path/output/resource bounds. `convert` also has a Windows
command-name collision. Conversion cannot recover intentional pixel design in
every image. Retain our existing Python Playwright harness and targeted semantic
interaction assertions. Scoring, combat, game engines and mandatory gameplay are
outside the requested portfolio experience.

Both MCP bridges depend on Aseprite, whose own
[EULA](https://github.com/aseprite/aseprite/blob/main/EULA.txt) has separate source
and redistribution restrictions. An MIT bridge does not license its executable.
Do not redistribute Aseprite binaries or make them mandatory CI artifacts.

## Default and optional qualification

The implemented default is original repository-owned Pillow drawing recipes,
CSS sprites/layers, a small restricted JS runtime, and Python Playwright. No
upstream code, artwork, font tables or generated bundles were copied. Concepts
such as native-pixel inspection and evidence-bound refinement are expressed in
repository-specific workflows. No additional attribution obligations are asserted
for those general ideas; any future copied code must retain its applicable notices.

Before installing an optional engine: pin a commit/release and lock dependencies;
recheck its full source and license; inspect install/build scripts and transitive
advisories; preserve notices; test clean Linux/Windows headless runs with temporary
workspaces; test timeout/output budgets and symlink confinement; and compare a
transparent prop, multi-frame atlas and layered environment against this project's
actual visual brief. Record failures and observed quality. Do not infer quality
from tool count, model recommendations or self-reported benchmarks.

A locally available external editor may export PNG/sheets for the existing importer
without running an MCP server. Keep editable sources, exact frame metadata and
permission declarations. Paid image generation is an optional authoring route
only when explicitly selected; host tool availability does not establish zero cost
or unattended GitHub Actions availability. The free default remains usable when
all external tools and network access are absent.
