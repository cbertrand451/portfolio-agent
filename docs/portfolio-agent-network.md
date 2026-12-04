# Portfolio agent network and included-allowance operation

This is the agreed implementation direction: a coordinator delegates to separate
specialist agents on signed-in Codex Cloud, while GitHub stores reviewed work and
runs deterministic builds, screenshots, tests and authorized deployment. The LLMs
own creative choices the user leaves unspecified. They do not invent source facts,
spending authority, personal claims, licensing rights or publication approval.

The small CPU model trials remain diagnostic evidence. Their providers are not
selected as production artists. Existing approved Illini artwork and source-repo
read-only boundaries remain intact.

## Defined agents and handoffs

The ten separate definitions are in `.codex/agents/*.toml`; the routing and usage
policy is `.agents/portfolio-network.json`. They inherit the selected parent model.
No separate model installation or API subscription is needed for each agent.

| Agent | Owns | Durable output |
| --- | --- | --- |
| portfolio_coordinator | Scope, source revision, dispatch, allowance checks, checkpoints and approval gates | run-checkpoint.json |
| repo_analyst | Pinned source understanding, real subject, data creation, technology, theme files and factual evidence | repository-evidence.json |
| creative_planner | Unspecified creative decisions, concept, mood, visitor goals and original ideas | creative-brief.json |
| visual_director | Source-derived colors or justified palette, theme, fine pixel scale, fonts, material ramps and lighting | visual-system.json |
| experience_architect | Page formats, reading flow, hero/card composition, component backlog, responsive behavior and motion plan | page-plan.json |
| story_editor | Human-focused narrative and evidence-linked project copy | story-draft.json |
| component_artist | One original silhouette, detailed asset, animation or component per bounded stage | component-manifest.json |
| frontend_builder | Approved-component assembly, HTML/CSS, Pixelify Sans, title generators and accessible authored interactions | preview-manifest.json |
| quality_reviewer | Independent factual, visual, mobile, interaction, attribution and approval checks | review-findings.json |
| release_steward | Exact approved artifact/destination checks and a reviewable release proposal | release-proposal.json |

```mermaid
flowchart TD
    C[Coordinator and allowance check] --> R[Repository analyst]
    R --> P[Creative planner]
    P --> V[Visual director]
    V --> E[Experience architect]
    E --> S[Story editor]
    S --> D{User reviews direction and source content}
    D --> A[Component artist: one silhouette]
    A --> H{User approves silhouette}
    H --> B[Component artist: detail and motion]
    B --> Q[Independent quality reviewer]
    Q --> F{User approves component}
    F --> W[Frontend builder]
    W --> Q2[Independent assembled-page review]
    Q2 --> U{User approves exact page}
    U --> L[Release steward]
    L --> G[GitHub checks and separately authorized publication]
```

The coordinator owns every handoff and bounded revision loop, including the ones
not expanded in the diagram. This is a network of separate agent contexts, not one
agent pretending to be all roles in a single prompt. Specialists cannot delegate
or recursively expand the network. Only the coordinator dispatches work.

Roles are invoked only when needed. Source evidence is reused for the same source
commit; approved components and unaffected sections survive later edits. One
specialist works at a time, one component is targeted per run, each stage gets at
most two specialist turns, and refinement stops after two rounds for user review.
These limits bound work; they are not token-price or completion guarantees.

## Approval and artifact boundaries

Each stage writes an immutable version under an isolated portfolio-owned run path.
Its checkpoint records role, exact source commit, predecessor input hashes, output
paths/hashes, decisions, assumptions, changed files, verification, unresolved items,
refinement count, next recipient and required human gate. Give agents only the
relevant predecessor packet and compact summaries, not the whole chat history.

Actual source/content, direction, silhouette, detailed-component, assembled-design
and publication reviews are separate. Preserve the existing digest-bound approval
mechanisms. A valid plan, rendered image, model critique, budget preflight, chat
preference or agent review does not fabricate canonical approval. An unapproved
base must not be frozen and decorated as if its silhouette had been accepted.
Edits must preserve visible approved regions, not only an underlay recipe.

The reviewer inspects candidate pixels first, then separately compares references
to reduce reference/candidate confusion. Failures remain failures. Human taste and
approval stay with the user. Release preparation cannot merge or publish itself.

## No additional spending policy

Use the current ChatGPT-signed-in Codex entitlement only. Do not introduce API-key
inference, account-login workarounds, paid fallback models, paid image generation,
paid runners, paid hosting, credit purchases, paid resets or automatic upgrades.
Standard speed and the selected inherited model are the default. Image tools are
optional only if their access and included-allowance billing are verified first.
Do not redeem promotional resets without the user's specific instruction.

Account-level controls are essential. OpenAI documents that existing credit
balances can be consumed after the included allowance is exhausted, that reload
can buy more credits, and that an instruction alone does not create a billing
approval screen. The user confirmed automatic reload is off in this session, and
the usage tool reported no usage credits. Do not change those settings. Stop new
work if a later check finds a credit balance or unverified reload status.
[Official credit behavior](https://help.openai.com/en/articles/12642688-using-credits-for-flexible-usage-in-chatgpt-personal-plans)

All agents share account allowance with other eligible usage. A network does not
multiply the allowance, and delegation can consume more tokens. Before each new
specialist, read the real host usage tool and check every applicable usage window.
Stop scheduling at 80% used (20% reserve), on stale/unknown data, on provider limits,
or when the next stage cannot be reasonably bounded. Checkpoint and report
`waiting_for_allowance`; resume only after a fresh usable allowance check.
Do not convert that state into project completion, launch another account, or
fall back to a billed provider.
[Official subagent behavior](https://learn.chatgpt.com/docs/agent-configuration/subagents)

`python -m portfolio_agent.network_preflight SNAPSHOT.json` is a conservative,
offline scheduling check. A real coordinator supplies fresh observations and
operator-confirmed account settings. It rejects stale/unknown usage, credit
fallback exposure, low reserve, incorrect branch, missing cloud delegation or an
already active specialist. It makes no model calls, launches no agents and changes
no billing settings. A supplied JSON snapshot is not an authentication attestation.

**This checker is not an account billing cap.** Other chats can change shared
usage, estimates are imperfect, and an active turn may consume more than expected.
The reserve is a precaution, not a guarantee of stopping at an exact percentage.
The no-extra-spend boundary depends on signed-in access, no paid fallback, and the
account's credit/purchase controls. If credits or automatic purchases are enabled
later, this setup cannot promise included-only usage until revalidated.

## Codex connection and deployment status

The host's read-only environment listing found a ready, runnable `portfolio-agent`
Codex Cloud environment associated with `cbertrand451/portfolio-agent`. Its saved
repository ref is `main`; the implemented application and these role definitions
are on `develop`. Never infer that the environment already contains the latest
network because its name matches. Check out and verify the requested develop
commit before reading instructions, and use a separate work branch for outputs.

No account IDs, cloud configuration IDs, credentials or usage snapshots belong in
public repository artifacts. Resolve the environment through the signed-in app.
No new cloud chat, always-on agent, schedule or automatic GitHub-to-Codex dispatch
is activated by this change. A saved runnable environment proves availability,
not successful end-to-end repository/tool/delegation access.

Project custom TOML discovery and `.codex/config.toml` controls are documented for
supported local Codex clients. The local concurrency default does not prove cloud
enforcement. In Cloud, the bootstrap must confirm actual delegation capability.
Use named custom roles where available; otherwise supply the same role file's
instructions to a real generic subagent. If real subagents are unavailable, stop
instead of substituting one agent role-playing the network. Verify permissions
and tooling in the actual cloud task; role instructions do not create separate
read-only sandboxes.

Use [codex-cloud-bootstrap.md](codex-cloud-bootstrap.md) as the launch instruction
for that connection preflight. It first checks capabilities and reports readiness;
it does not start a website-generation run. A manual signed-in task is the initial
connection. Automatic repo-event dispatch is a later integration that needs a
supported subscription-authenticated mechanism and end-to-end usage checks; do
not silently replace it with a paid API pipeline.
[Cloud setup documentation](https://learn.chatgpt.com/docs/environments/cloud-environments)

## Implemented versus pending

Implemented here: role definitions, explicit handoff policy, local concurrency
default, offline usage-preflight checker and tests, durable architecture and cloud
bootstrap instructions. A separate agent reviewed the plan's authority boundaries.

Still pending: a small signed-in cloud preflight proving the develop checkout,
fresh usage observation, actual specialist delegation, component preview tooling
and checkpoint/resume path. Its result must be observed before marking
`cloud_preflight_verified` or enabling any unattended dispatcher. No production
generation, new image tool, model switch or publication is claimed by these files.
