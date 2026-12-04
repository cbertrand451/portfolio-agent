# GitHub component model comparison

The first comparison has completed. Read the [retained results and visual review](model-qualification/components-v1/README.md).
Three pipelines completed, six failed under their limits, and no result met the
approved artwork standard. No production artist was selected.

This is an explicit, bounded qualification experiment, not automatic production
generation. The approved Illini study and original dashboard repository are not
changed. All artwork, layouts, writing and model critiques remain proposals.

Three full pipelines run on the same standard GitHub Ubuntu CPU hardware:

| Model | Pinned Ollama manifest SHA-256 | Vision critique |
| --- | --- | --- |
| qwen3.5:4b | d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04 | Actual rendered PNG and reference |
| qwen3.5:9b | 56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90 | Actual rendered PNG and reference |
| qwen2.5-coder:7b | dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364 | Recipe only; cannot claim visual inspection |

Small manifests were read from the public Ollama registry before the run. The
existing pinned Ollama runtime verifies the downloaded model identity before
inference. Model weights are downloaded only inside ephemeral GitHub runners.
The laptop does not serve inference or need to remain awake once the push starts
the workflow. This comparison uses no paid inference API, GPU runner or secret.

## Equal tasks, separate steps

Nine independent jobs cover each model × each component:

* A 64×64 shaded basketball with a recognizable stepped silhouette and seams.
* A 192×256 framed collectible project card with an arena/court subject.
* A 320×200 storytelling component about gathering basketball data.

Each job performs five calls with the **same model throughout**: composition plan,
base shapes, detail overlay, critique, and replacement detail overlay responding to
a specific revision request. Sixteen shared material colors, 96 rectangles per
layer, and integer pixel runs permit more detail than the previous six-color,
32-shape whole-illustration format. The base stays frozen by renderer construction
for the comparison; it is not falsely labelled user-approved. A changed recipe
alone does not establish that a requested artistic correction succeeded.

This tests declarative component layouts and pixel recipes. The authored renderer
turns model choices into actual HTML/CSS, motion and responsive previews. It does
not execute model-written HTML, JavaScript, Python, shell or downloaded drawing
programs. Arbitrary front-end code generation is not qualified by this trial.
No image generator or fine-tuned pixel-art model is being tested.

The build stages get the same textual reference guidance. Vision-capable models
additionally see the generated PNG and an inspiration-only saved reference during
critique. This difference is explicit; it is a capability comparison, not a claim
of identical multimodal input to a text-only model. Reference originals remain
unchanged. Generated factual prose still requires content review.

## Evidence and limits

The workflow `.github/workflows/component-trials.yml` runs only on its named
validation branch (or explicit trusted dispatch). It has read-only repository
permissions, no source-repo checkout, no deployment and no discovery-ledger write.
Every job is bounded to 45 minutes; calls have 600-second timeouts and a shared
32-minute inference budget. Identical context/output ceilings and decoding options
are recorded by the implementation. Setup and individual call times are separate.

Artifacts retain prompts, raw synthetic responses as inert text, validated
recipes, original PNGs, revised PNGs, layout previews, model identity, timing/token
metrics and browser screenshots. Failed calls remain failures, without mock art
or silently repaired geometry. Artifact retention is 30 days; durable selected
evidence and findings should be copied into a new versioned review folder.

Browser checks cover mobile/desktop layout, font loading, local-only assets and
reduced motion. They do not establish artistic quality, keyboard gameplay or
semantic factual accuracy. Visual inspection must compare actual 1x assets and
screenshots against the frozen brief and the approved reference. Select a model
only after inspecting its results and revision-following; no aesthetic scores
are invented from rectangle counts or automated checks.
