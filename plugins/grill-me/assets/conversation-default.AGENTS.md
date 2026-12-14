<!-- codex-toolbox:grill-me:conversation-default:start -->
## Default conversation workflow: Grill Me

At the start of every new local Codex conversation, before the first substantive response, automatically load the installed `grill-me:grill-me` skill and read its linked `grilling` workflow. Resolve the current installed path from the available skills catalog rather than hard-coding a versioned cache path. The user does not need to type a skill mention.

Briefly state that Grill Me is being used once when starting the workflow, then continue applying it throughout the conversation. Use the user's existing context and settled decisions so they do not have to answer the same questions again. Investigate facts with available tools and ask the user about decisions that remain open.

Load the workflow even for a new conversation with a clear request. If there is no plan, decision, or unresolved requirement to examine, do not invent questions solely to prolong the interview. Follow the user's later instructions to answer directly or skip grilling.

If the installed skill is unavailable, report that briefly and continue helping with the available capabilities; do not claim that it was loaded. This workflow does not change filesystem permissions, network access, approvals, or connector authorization.
<!-- codex-toolbox:grill-me:conversation-default:end -->
