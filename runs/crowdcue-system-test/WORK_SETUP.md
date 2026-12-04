# One-time Work event-trigger setup

The native GitHub mention probe failed twice: the Codex bot requested an
environment. Publishing the newer Cloud environment did not fix that lookup.
The operator reports the documented legacy settings URL opens ChatGPT home.
Do not repeat that URL as a working setup instruction.

The supported alternate route is a Work GitHub event-triggered task on web or
supported mobile apps. The current desktop session has no webhook-schema or
trigger-creation tool; its schedule-only tool cannot configure this trigger.
Do not substitute polling or an API-key pipeline.

[Official event-task guidance](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex#create-an-event-triggered-work-task).
Availability still depends on account/workspace controls. A setup prompt is not
proof that a task was created or will execute in the intended Cloud environment.

## Copy once into a new Work chat on web/mobile

```text
Create exactly one event-triggered task named CrowdCue GitHub approvals.
Trigger on new top-level PR conversation comments in
https://github.com/cbertrand451/portfolio-agent/pull/3
Only handle comments authored by cbertrand451. Restrict to this repository and
PR number; do not broaden the scope. Do not add a polling schedule.

Use my connected GitHub account and signed-in Work/Codex plan only. No API keys,
paid services, purchased credits, upgrades, paid resets, token copying or billing
changes. Use the published portfolio-agent Cloud environment if the task supports
selecting it. Stop and report if the required event, environment or tools cannot
be selected; do not replace the task with a reminder or monitoring schedule.

For each event, refetch the PR and comment from GitHub and follow
runs/crowdcue-system-test/EVENT_TASK.md from PR head branch
codex/crowdcue-system-test. First perform only its bounded Connection probe:
post the expected marker, pinned source commit and actual task link on PR #3.
Do not generate, approve or publish during this probe. This setup request does
not approve source content, design or publication.

Show the saved Trigger, Condition, Prompt and task link so I can verify setup.
```

Check the saved task really shows a GitHub event trigger for PR #3 and the author
condition. A saved task is not an execution test. After setup, the coordinator
posts one new non-mention connection probe and checks for an actual task-linked
reply on the PR. Keep the failed native mention route inactive.

The full system is still incomplete: authenticated phone-approval intake,
real signed-in artifact generation/import and deployment gates need implementation
and live verification after the event bridge works. Do not claim these files
activate that system.
