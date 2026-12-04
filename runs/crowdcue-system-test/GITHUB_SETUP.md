# Required one-time GitHub-to-Codex setup

## Observed live result

A real PR comment was submitted to Codex on
[the CrowdCue run PR](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418216779).
The authenticated Codex bot
[replied](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418221490):

> To use Codex here, create an environment for this repo.

Thus the event reached Codex, but it did not start an agent task. No full-system
success, generation or approval is claimed.

## One-time operator action

1. Open [the environment settings link returned by the bot](https://chatgpt.com/codex/cloud/settings/environments)
   in the signed-in account that owns this GitHub connection.
2. Create or select the GitHub integration environment for
   **cbertrand451/portfolio-agent**. Use **develop** as the source/base branch;
   the actual task must inspect PR #3's head **codex/crowdcue-system-test**.
3. Keep API keys and paid services absent. Do not change billing, credits or reload.
   If the page requires an upgrade, paid reset or unsupported setup, stop and
   report that requirement. Do not export authentication tokens into Actions.
4. Return to PR #3 and retry the existing bounded connection probe with a new
   comment, or tell the coordinator the environment is ready so it can retry.
   Require an actual agent task link plus the expected acknowledgment before
   claiming dispatch works.

The current session's newer Cloud environment is already runnable; its existence
has not satisfied this separate GitHub integration lookup. OpenAI documents that
[Codex Cloud (Legacy)](https://learn.chatgpt.com/docs/environments/cloud-environment)
continues to support the GitHub integrations. This session has no tool for creating
that legacy environment. The settings page, not a repository JSON flag, controls it.

## After setup

The next task tests actual separate-agent support and connected GitHub reads/writes
in that execution path. Then the coordinator must finish authenticated, replay-safe,
digest-bound approval intake and post the first source-content review here. Phone
approval is a GitHub action/comment that starts the next real stage; no repeated
Codex chat prompt should be required once verified.

Those remaining integration steps are not implemented by this document. Do not
enable the older simulated worker or claim it is live agent generation. No site
is deployed before exact publication authorization.

## Alternate product route

If the native integration is unavailable to the account, eligible users can
configure a narrowly scoped GitHub PR-comment event task in Work on web/mobile.
[Official event-task guidance](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex#create-an-event-triggered-work-task)
says desktop cannot create/edit those triggers. This session offers no webhook
schema/creation tool. Use PR #3, author cbertrand451, and EVENT_TASK.md as the fixed
prompt. Keep only one transport enabled; do not silently substitute a polling task.

The [Codex GitHub Action](https://learn.chatgpt.com/docs/github-action) documents
an OpenAI API key prerequisite, so it is excluded by the operator's policy.

## Retry after publication

The operator published the environment with full internet access. A
[new actual trigger](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418561011)
received the
[same bot prerequisite](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418564946).
No agent task started. The current Cloud status shows a newer published
configuration, but this does not establish registration with the legacy GitHub
integration. Repeating internet-access changes is not a verified repair.

The official legacy guide links
https://chatgpt.com/codex/settings/environments (without `/cloud/`). The operator
is checking whether that opens a separate legacy setup or redirects to the newer
interface. If legacy creation is unavailable, use the supported Work event-task
route rather than claiming the native route works.

## Legacy settings link unavailable in operator session

The operator reports the documented legacy URL opens ChatGPT home. Do not send
them through that link again. Continue with [WORK_SETUP.md](WORK_SETUP.md), which
contains the supported web/mobile event-task setup request. The native bridge
remains unverified; no generation or approval has been activated.

## Verified Work event bridge

The operator created the Work GitHub event task. A fresh
[non-mention request](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418768371)
started a recorded run that completed and posted the
[matching challenge reply](https://github.com/cbertrand451/portfolio-agent/pull/3#issuecomment-7418785934).
No polling schedule was used. Native legacy dispatch remains failed. Actual Cloud
execution and real specialist availability inside the event task are the next
preflight; unknown inherited environment details must not be treated as proof.
