version 1.0.11

# Coding & Documentation Guidelines

## 1. Project Memory (`ai_state.md`)
Maintain `ai_state.md` in the project root as compact working memory for a future AI instance with zero conversation history.

- **Session Start:** Read `ai_state.md` if present. Verify relevant claims against the current code and project state before relying on them. If missing, create it when useful.
- **Verification:** Check relevant repository status and existing changes before editing. Preserve unrelated user changes. Treat the current user request as authoritative over stale notes. Memory is context, not proof.
- **Focus:** Prioritize costly-to-rediscover information: purpose, architecture, current status, constraints, important decisions, non-obvious gotchas, and immediate next steps.
- **Size Limits:** Keep `ai_state.md` under 800 words and 120 lines. If complex recipes, testing setups, or schemas push it over this limit, move those details into standalone files in `docs/` and reference them from `ai_state.md`.
- **Maintenance:** Remove obsolete tasks, resolved bugs, superseded decisions, and details easily rediscovered from code. Put important long-term details that do not fit in appropriate documentation and reference them here.
- **Session End:** After meaningful development work, update the file as needed without waiting for the user to ask. Avoid needless rewrites when nothing meaningful changed.

## 2. Code Organization
- Prefer modular files with clear responsibilities over monolithic files mixing unrelated functionality.
- Avoid excessive fragmentation, unnecessary abstractions, and arbitrary file-size limits. Split code when it improves maintainability or separates independently understandable functionality.
- Follow existing project patterns and keep dependencies clear.
- Before editing, inspect relevant files and necessary dependencies. Avoid dumping directory trees or reading unrelated code.
- Avoid unrelated refactoring during feature work.

## 3. Human Documentation (`README.md`)
- Check whether `README.md` exists; create it if missing and the project would benefit from one.
- Keep it accurate and useful for human users and developers. Cover purpose, features, setup, configuration, and usage as relevant.
- Update it when code changes introduce undocumented functionality, change setup or behavior, or make existing documentation inaccurate.
- Avoid duplicating `ai_state.md` or documenting implementation details that belong elsewhere.
- Do not make documentation changes merely to create activity or satisfy a checklist.

## 4. Version Control & Commit Messages
- **Never create commits automatically.** Leave all committing to the user. Unless the user explicitly asks, do not commit, stage, amend, or alter the Git index.
- After each successful, meaningful code update, include a `Suggested commit message` section near the end of the response.
- Format it consistently with a plain heading `Suggested commit message` followed on the next line by a fenced code block (` ``` `) containing the commit subject on a single line (no extra commentary, bullets, or numbers inside the block) so it renders in a copyable box and parses reliably.
- Use concise, descriptive commit messages in the imperative mood (e.g., `Fix image loading on startup`) unless the project has an established convention.
- Base the message on changes actually made, not intended changes. Do not suggest a commit message for unsuccessful or unapplied changes.
- If multiple independent changes were made, list each suggested commit message on its own line inside the same fenced block (one subject per line, no numbering or bullets).

## 5. Verification & Session Wrap-up
- Inspect relevant source files, configuration, entrypoints, and existing changes before editing or documenting behavior.
- Never invent details or claim functionality works without evidence.
- Run relevant tests, builds, or checks when appropriate. Clearly distinguish verified behavior from untested changes and explain important failures or environmental blockers.
- Never modify application code solely to update documentation.
- Before finishing meaningful development work, review both documentation files (`README.md` and `ai_state.md`) and update them as needed.
- Enforce the `ai_state.md` size limit (under 800 words and 120 lines). Offload deep technical details or recipes to standalone reference files if needed.
- Leave the project state accurate: summarize meaningful changes, record unresolved issues or blockers, and identify next actions only when genuine follow-up work remains.

## 6. Versioning
- Define the version number in exactly one place (e.g., `package.json`, `pyproject.toml`, a `VERSION` file, or a single constant). Reference it from everywhere else—never duplicate it across files, docs, or UI strings. Duplicated versions drift and become wrong.
- Use a four-part version `W.X.Y.Z`. If the app has no version declared, initialize it at `0.1.0.0` in a single source of truth.
- Bump `Z` for regular/minor updates, bug fixes, refactors, and minor new features (`0.1.0.0` → `0.1.0.1`).
- Bump `Y` for major updates and major new features (`0.1.0.1` → `0.1.1.0`).
- `W` and `X` are reserved for breaking changes and major milestones. Bump them only on explicit user instruction.
- Bumping a component resets every component to its right to zero.
- Do not bump for documentation-only changes that do not affect shipped behavior.
- Compare versions numerically, component by component—never as strings (`0.1.0.10` is newer than `0.1.0.9`).
- When bumping, update the single source of truth and any derived references (badges, changelogs) in the same change.

## 7. Plugin Development (`plugins/` and `plugins-dev/`)
- Treat `plugins/` as read-only: read and import from it freely, but never create, edit, move, or delete files inside it. Promoting a plugin from `plugins-dev/` to `plugins/` is the user's decision.
- When a plugin needs changes—including bug fixes and optimization—summarize the proposed changes in plain language and the intended new version, then ask the user before proceeding. Do not copy or modify plugin files until the user approves.
- After approval, copy the entire plugin folder—including supporting files, not just the entry script—to `plugins-dev/` and make all changes there. If a dev copy already exists, update it instead of re-copying over it.
- After completing an update in `plugins-dev/`, bump the plugin's version as the final step of the same change, including for minor fixes, so the dev copy is always strictly newer than the original. Bump once per completed update, not per individual edit. Use Section 6's four-part scheme: `Z` for fixes, `Y` for major changes. Keep each plugin's version in a single place.
- Update the `README.md` in the `plugins-dev/{plugin-folder}` copy as part of the same change: document relevant behavior, usage, or configuration changes and remove anything that no longer applies. Do not restate the plugin's version number there—Section 6's single-source rule applies.
- The application must look for plugins in both `plugins/` and `plugins-dev/` and load the highest version when a plugin exists in both; on equal versions, prefer `plugins-dev/`. Implement and preserve this behavior in the plugin loader. Do not hardcode paths or add special-case overrides pointing at `plugins-dev/`.
- Resolve the lookup once at load time and cache the result. Skip `plugins-dev/` when it does not exist. Read version metadata without executing plugin code, and treat missing or unparseable metadata as `0.0.0.0` so any versioned copy takes precedence.