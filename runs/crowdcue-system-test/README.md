# CrowdCue live system test

The real GitHub-to-Work event bridge is now verified: a fresh PR comment started a
recorded task run and produced a challenge-matching reply on the PR. This proves
event delivery and reply. Hosted shell, real separate-agent access and isolated
control-checkout implementation have also been observed. The phone source-review
handler is implemented and tested; its first real human approval, creative site
generation and deployment are still pending.

- [Fresh event request](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418768371)
- [Actual task reply](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418785934)

## Source review

Pinned source: [CrowdCue implementation](https://github.com/cbertrand451/CrowdCue/tree/6a1ed0c06bf3e5a80c97d79c25c7ac93c50283bd),
branch `codex/crowdcue-build`. `main` contains specifications, not the implementation.
Source files stay read-only; proposed site files belong to portfolio-owned paths.

A real separate `repo_analyst` inspected the source. Its
[repository evidence](01-source/repository-evidence.json) and
[checkpoint](01-source/checkpoint.json) are saved here.

The proposed portfolio facts are:

- CrowdCue coordinates Spotify party requests across guest, host and display views.
- Source and test declarations cover requests, moderation, voting, session playlists
  and live updates; these behaviors have not been exercised in this run.
- Stack: TypeScript, React/Vite, Fastify and PostgreSQL.
- The source palette uses charcoal/black, white and green `#65b32e`.
- Spotify handles playback; CrowdCue is not an audio player.
- No verified public demo URL or measured impact is claimed.

Evidence SHA-256: `88eba40748e9f36a9c21cccd3d46c327ede7180ce2136d39ba8b10d38007ff7d`.
This is proposed source content, not approval of the design or publication.

## Phone workflow

The control PR will hold stage summaries, candidate screenshots, exact artifact
hashes and the next copyable approval command. GitHub comments are the review
surface; no repeated prompt in the Codex app should be needed once the event
bridge is actually verified. Each command author must be refetched and verified
as `cbertrand451`; bot messages and event payload text cannot supply approval.

The intended gates are source content, direction, each component silhouette,
component detail, assembled design and exact publication destination/artifact.
Approvals must be bound to unchanged hashes. A request for edits does not approve.
A PR merge, thumbs-up reaction or agent review does not silently approve all gates.

Native non-review GitHub mentions are an integration probe, not a promise that
this account has the legacy task route configured. The documented Work webhook
route requires web/mobile configuration and is the alternate path if the probe
fails. The API-key Codex Action and old simulated worker are excluded.

## Completion criteria

The run is complete only after a real GitHub event starts an agent, human review
advances the run from a phone, actual project HTML/assets are generated and tested,
and separately authorized deployment produces the intended live site. Source,
artifact, review, task and deployment links must be recorded. Current `run.json`
tracks what has actually been observed; declarations are not enforcement.

## Current human review

The [source-content review is ready on PR #3](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7419069600).
The independent coordinator reran all 31 adapter tests and lint/format checks.
No source approval has been posted or synthesized by an agent.

A real exact approval comment triggers validation and an atomic source receipt,
then independent verification and separately serialized creative planning in the
same event task. Direction/wording approval is the next phone review. Other human
gates remain separate; site generation and publication are not yet complete.
