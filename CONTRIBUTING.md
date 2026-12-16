# Contributing

## Workflow

- Write acceptance criteria in an ignored local specification under `.local/`.
  Do not commit specifications, credentials or unfinished annotation sheets.
- Keep each commit narrow: one coherent behavior change and focused tests.
- Run `python -m pytest -q`, `ruff check .` and `ruff format --check .`.
- Use pull requests with a rationale, verification and known limitations.
  Dependent PRs name their base PR; merge dependencies first.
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
