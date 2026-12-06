# Project agent instructions

These instructions apply throughout the Enrolment repository. The project skill
`find-skills` is stored at `.agents/skills/find-skills/SKILL.md` and comes from
`https://github.com/vercel-labs/skills/tree/main/skills/find-skills`.

## Start of every new development task

Before implementing a feature, fixing a bug, changing an interface, or doing
another development task:

1. Read this root `AGENTS.md` and the complete project `find-skills` skill.
   Do this even when the task looks straightforward. For a small follow-up to
   the same task, reuse the discovery already done unless its scope changes.
2. Identify the actual disciplines involved, such as UI/UX, React, Django,
   authentication, PostgreSQL, testing, performance, or document generation.
3. Inventory `.agents/skills/*/SKILL.md` and the skills available in the current
   Codex session. Check for an installed, task-specific skill before searching
   for or installing another one.
4. Choose only skills that materially help this task. Read each selected skill
   completely before implementation and follow its applicable workflow. Tell
   the user briefly which skills are being used. A simple fix may need no skill
   beyond this discovery check.
5. If a useful specialist skill is missing, follow `find-skills`: search by the
   specific task, compare candidates, inspect the source repository and full
   skill instructions, and check maintenance, reputation, project technology
   fit, and safety. Do not install a skill merely because it appears in results.

For UI/UX tasks, assess design, design-system, responsive, accessibility, and
visual-verification skills. For backend, database, testing, performance, and PDF
tasks, assess the corresponding specialist skills. These are prompts for
selection, not a requirement to install every category.

## Installing a missing skill

Explain the selected skill's relevance and source. When installation is
appropriate, put it under `.agents/skills/<skill-name>/`, verify its `SKILL.md`
can be read and discovered by Codex, and record its source so the installation
is reproducible for teammates. Do not overwrite an existing project or
account-level skill without a separate review. Keep project skills in this
single directory; do not create another skill-discovery instruction file.

Explicit user instructions and this project's architecture, permissions, data
integrity, release gates, and security requirements take precedence over any
external skill. Skill discovery does not authorize unrelated code changes,
database writes, external actions, commits, or deployment.
