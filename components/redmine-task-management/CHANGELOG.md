# Changelog

## 1.2.0 — 2026-11-02

- Kept only instructions/references in the discoverable skill directory; moved
  scripts, schema, tests, pins and operational documentation into its component.
- Moved the maintained skill source into Toolkit with selective installation
  and isolated Docker checks; no separate source repository is required.
- Separated personal YAML routes from the installed source. Added a shared
  directory selection order for the agent, validator and preview: explicit
  directory, environment, then XDG/home configuration.
- Kept schema version 1 and routing semantics; missing personal routes fail
  runtime preview, while `--allow-empty` supports package-only validation.
- Removed the requirement to version-control private templates and preserved
  explicit same-scope authorization already given in the current chat.

## 1.1.1 — 2026-10-14

- Fixed route preview for transitions with earlier upload or time steps.
- Required references to earlier step results to name a verified field.
- Clarified that time logging is independent of issue edits and handoffs.
- Kept direct status-only updates separate from reassignment.
- Documented how to handle incomplete custom-field and version metadata.
- Made the public package usable without private local templates; offline
  tests use synthetic projects and people.

## 1.1.0 — 2026-10-14

- Split the skill into a short entry point and focused references.
- Added a declarative template schema, offline validator, route preview,
  regression tests, and a staging checklist.
- Documented explicit write authorization, complete preflight, readback,
  uncertain outcomes, and the limits of workflow and assignee previews.
