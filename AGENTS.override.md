# Agent Instructions for This Repository

## Rules

- When `DOCS_AS_CODE_TOOLS` is unset, offer once to clone `docs-as-code-tools` to a shared path and add `export DOCS_AS_CODE_TOOLS=<path>` to the user's shell profile; change the profile only with the user's OK.
- When `scan-private` reports no pattern file, offer to create `~/.config/agent-fleet/private-patterns.txt` (one extended regex per line: hosts, private repos, agent and user names) with the user's names, and to set it as the repository's `PRIVATE_PATTERNS` Actions secret with `gh secret set PRIVATE_PATTERNS < <file>`; never print the patterns.
