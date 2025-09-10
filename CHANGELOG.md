# Changelog

All notable changes to this project will be documented in this file.

## [0.1.0] - 2025-09-10
### Added
- Initial repository structure and documentation.
- `scripts/enhanced_analysis.py` with CLI flags `--pdf` and `--out`.
- Analyzer outputs: `requirements_metadata.json`, `project_plan.csv`, `tech_inventory.json`, `category_summary.json`, `jira_export.csv`.
- Staffing and planning enhancements: `roles.json`, `roles.csv`, `phase_staffing.json`, `phase_staffing.csv`.
- `scripts/run_analysis.ps1` and `scripts/run_analysis.cmd` helpers.
- Distribution/package helpers: `RFP-Analyzer-Package.zip`, `scripts/package_full.cmd`.
- GitHub publish helper: `scripts/publish_github.cmd`.
- Config scaffolding under `config/`: `pricing_config.json`, `risk_model.json`, `module_map.json`.
- Documentation: `README.md`, `RUNBOOK.md`, `CONFIGURATION.md`.

### Changed
- Updated `scripts/README.md` with analyzer usage and outputs.
- Enhanced analyzer to generate consolidated `project_plan.csv` and `roles.json`.

### Notes
- Next planned feature: `scripts/cost_estimator.py` to consume analyzer outputs + `config/` for fixed-price cost modeling and quotes.
