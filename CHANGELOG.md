# Changelog

Notable changes to DecideSQL are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [semantic versioning](https://semver.org/).

## [Unreleased]

### Added

- The community files of IBM's open-source repository template: a code of conduct (Contributor Covenant 3.0), the
  maintainers, a security policy, and the configuration of the DCO bot and of Mend's dependency scan.
- A copyright and SPDX license header in each source file.

## [0.1.0] - 2026-11-30

First public release.

### Added

- `decide()` and `decide_raw()` as vectorized DuckDB functions, and the `p_any`, `p_none`, `p_count` and `p_var`
  aggregates, which are NULL for a group with a missing decision.
- `DecideSQL`, which opens a bundled dataset or any DuckDB database, with `explain()` and `prefetch()`.
- A decision store that keeps every live decision as Parquet files in `$DECIDE_SQL_HOME`.
- Platt calibration maps, stratified label draws and calibration error.
- Live deciders behind the `/v1/systemone` API or an OpenAI-compatible endpoint, configured in TOML files, and
  cascades of two deciders.
- `decide-sql serve`, with a zero-shot NLI backend that runs on a laptop and wrappers for the reference runtimes of
  pplx-decider v1.2 and elephant-1.
- The Vehicles dataset, the recorded decisions of 18 deciders on DecideBench's three datasets, the text reference and
  the benchmark's queries; `decide-sql data fetch` builds Movies and Products from their sources.
- A web interface with four views, a guided tour, and a page for voting on texts whose labels are disputed, which a
  separate listener (`--visitor-port`) can serve to other devices without the rest of the interface.

[Unreleased]: https://github.com/decidesql/decide-sql/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/decidesql/decide-sql/releases/tag/v0.1.0
