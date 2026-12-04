# GitHub component model trials: no artist qualified yet

[Original GitHub run](https://github.com/cbertrand451/portfolio-agent/actions/runs/47267608867)
used revision `ce87283` and the three pinned models in
[`../../component-model-trials.md`](../../component-model-trials.md).
All nine jobs ran on GitHub CPU runners. No model weights were downloaded to the
laptop, and no paid inference service or GPU runner was used. The run is complete;
its failed jobs are retained as failures, not silently replaced with mock artwork.

`comparison.json` records artifact IDs, elapsed times, call metrics and hashes of
every original artifact file. Model/case folders preserve downloaded bytes exactly.
They are diagnostic evidence, outside the accepted visual-reference catalog.

## Measured results

| Model | Basketball | Collectible card | Story component |
| --- | --- | --- | --- |
| Qwen3.5 4B | Revision call timed out; 25m 56s total | Completed; 6m 31s | Base exceeded canvas; 7m 44s |
| Qwen3.5 9B | Completed; 18m 29s | Completed; 24m 17s | Base call timed out; 11m 35s total |
| Qwen2.5-Coder 7B | Detail call timed out; 18m 29s total | Base call timed out; 11m 13s total | Base call timed out; 12m 04s total |

These times include setup; per-call timings and token metrics are separate in the
JSON. Calls were capped at ten minutes. A timeout establishes failure under this
budget, not that a model could never produce a result with a different runtime,
prompt or representation. Non-streaming timed-out calls did not retain partial
output, so their precise generation failure mode is unknown.

All nine planning calls returned valid plans. Three complete pipelines reached
revised artwork and browser checks. Five jobs had usable partial or full browser
captures; this is not five complete pipelines. None of the rendered results meet
the user's approved craft reference. More completed calls did not establish a
better artist: the 9B model was slower and its completed images were still weak.

## Agent visual findings

The agent opened the completed first/revised PNGs at 1x, partial basketball PNGs,
mobile previews for all completed components, and desktop card previews. Actual
assets and screenshots support the following findings; these are agent evaluations,
not a human approval or an invented aesthetic score.

* **4B card:** first artwork is a largely flat brown rectangle. Its revision is a
  flat steel-colored panel with edge marks, not an arena with material detail.
  The prose describes court textures that are not visible.
* **9B card:** first artwork is horizontal color bands. The revision adds a few
  small marks but no recognizable court, environment, layered materials or depth.
  Its title is below the image, rather than the large central card title requested.
* **9B basketball:** a coarse orange/block composition with a pale central cluster
  does not read convincingly as a round basketball with seams. The revision makes
  small changes but does not solve the silhouette or fine-detail requirement.
* **Partial basketballs:** the 4B result is a few cream/white blocks; the coding
  model's retained base is a tiny outlined square. Neither qualifies as the asset.
* **Story tests:** no valid rendered story asset was produced. The 4B model's base
  contains rectangles outside 320×200 (for example x=300, w=30); no clipping or
  fabricated successful render was used to conceal that failure.

The card critiques recognize the blank panel or abstract bands. However, the 9B
basketball critique describes a hoop, pole and ball that belong to the reference
image rather than the candidate. Other critiques also drift toward copying the
reference scene. Image understanding is useful but is not a reliable approval gate.

## What the experiment says about the workflow

The experiment split planning, base, details, review and revision into separate
calls, but it **did not implement the proposed human approval checkpoints**.
The base was frozen by the test renderer, without claiming user approval. Freezing
a bad base then prevents a detail-only revision from repairing the foundation.
An overlay can also hide a preserved base, so an unchanged base recipe does not
prove visible artwork preservation. These limits make the experiment a diagnostic
of this particular pipeline, not proof that staged pixel-art generation is futile.

The current rectangle-by-rectangle output asks a small language model to perform
too much spatial work. Merely increasing the rectangle budget did not produce the
desired result. The evidence supports a next experiment with one object at a time,
an actual silhouette approval checkpoint, and higher-level editable pixel drawing
primitives or a carefully authored asset library. Planning/composition and rendering
can still be separate tasks handled by the same model; no model routing is required.

Candidate-only critique should precede a separate reference comparison to reduce
reference confusion. Approved base assets should be protected with explicit edit
regions, not only a frozen underlay. Final composition still needs desktop/mobile
review, source-fact review and the existing publication gates.

## Authored viewer defect and correction

The original viewer could collapse the 4B card's illustration to a sliver on desktop:
ordinary grid fractions allowed the text column's intrinsic width to consume the
narrow card. The original no-overflow check did not catch this. This is an authored
viewer defect, not evidence about the model's ability to draw.

`viewer-fix-v2/` contains new previews of the **same model PNG bytes**, with bounded
grid columns and a stacked layout for narrow cards. Its provenance files verify
unchanged assets. New desktop/mobile captures and an artwork-width regression check
pass. These are local renderer-only captures, not another GitHub model trial, and
the original HTML/screenshots remain intact. The artwork still fails visual review.

## Validation and disposition

The original source revision passed all GitHub CI jobs, including Python 3.11,
3.12, 3.13 and frontend/wheel qualification. Python 3.11 reported 991 passed and
30 skipped. Subsequent viewer regression checks passed all nine local component
tests, including the three layouts in real desktop/mobile Chromium. Skipped tests
are not silently counted as passed. See the workflow and individual reports.

No model is selected as a qualified production artist. The global generation
profile, approved Illini design, source dashboard repository and live website were
not changed. Automatic discovery and publication remain inactive. A small sample
with fixed prompts is insufficient to declare the best free model generally.
