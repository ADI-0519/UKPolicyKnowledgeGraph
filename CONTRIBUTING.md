# Contributing

## Workflow

- `main` contains released work; `dev` is the integration branch and starts from
  the latest release. Keep both long-lived branches.
- Create topic branches from an up-to-date `dev`, and target their pull requests
  at `dev`. When a change depends on another open PR, name that dependency and
  merge it first.
- Write acceptance criteria in an ignored local specification under `.local/`.
  Do not commit specifications, credentials or unfinished annotation sheets.
- Keep each commit narrow: one coherent behavior change and focused tests.
- Run `python -m pytest -q`, `ruff check .` and `ruff format --check .`.
- Include a rationale, verification and known limitations in each pull request.
  Wait for CI before merging. Use merge commits to retain the focused commits.
- Release tested work through a `dev` -> `main` pull request. After the release,
  fast-forward `dev` to `main` so the next topic branches include that release.
- Delete topic branches after their changes have been merged; do not delete
  `main` or `dev`.
- Do not push changes directly to `main` after the initial import.

## Branch Naming

Use clear branch names such as:

- `feature/kg-schema`
- `feature/data-ingestion`
- `fix/ttl-validation`
- `docs/report-updates`

## Research integrity

- Never fill human annotation fields with model-generated judgments.
- Keep candidate pools and cached outputs frozen across filter ablations.
- Do not infer per-relation correctness from event-level labels.
- Record sampling, prompt, threshold and source-window changes as new benchmark
  versions. Never silently replace an experiment or hide failed runs.
- Avoid force-pushing shared branches. Preserve the original source graph;
  completion produces a separate output graph and decision audit.
