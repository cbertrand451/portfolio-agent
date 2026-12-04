# Component trial images — unapproved

These are actual GitHub-generated PNGs, not illustrative mockups. They did not
meet the approved pixel-art standard. Read the [results and limitations](README.md)
before interpreting completion as design quality. Original responses, recipes,
timings and failed attempts are preserved beside the images.

| Stage | Qwen3.5 4B card | Qwen3.5 9B card | Qwen3.5 9B basketball |
| --- | --- | --- | --- |
| First | ![4B first card](qwen35-4b/card/first.png) | ![9B first card](qwen35-9b/card/first.png) | ![9B first basketball](qwen35-9b/basketball/first.png) |
| Revised | ![4B revised card](qwen35-4b/card/revised.png) | ![9B revised card](qwen35-9b/card/revised.png) | ![9B revised basketball](qwen35-9b/basketball/revised.png) |

The original card viewer also had a desktop grid bug. The following corrected
captures use exactly the same model PNG bytes and no new inference:

* [4B corrected desktop card](viewer-fix-v2/qwen35-4b/browser/revised-1100.png)
* [4B corrected mobile card](viewer-fix-v2/qwen35-4b/browser/revised-390.png)
* [9B corrected desktop card](viewer-fix-v2/qwen35-9b/browser/revised-1100.png)
* [9B corrected mobile card](viewer-fix-v2/qwen35-9b/browser/revised-390.png)

No story image was successfully rendered. The partial basketball attempts from
[4B](qwen35-4b/basketball/first.png) and the [coding model](qwen25-coder-7b/basketball/base.png)
remain available; neither completed its revision pipeline.
