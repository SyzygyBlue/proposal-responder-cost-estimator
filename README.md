# Proposal Responder & Cost Estimator

End-to-end toolkit to analyze public-sector RFPs and produce actionable planning and cost artifacts.

- Extracts sections and requirements from an RFP PDF
- Enriches requirements with categories, technologies, LOE, priority, staffing, and dependencies
- Exports planning views (project plan CSV), Jira import CSV, roles and phase staffing
- Provides configurable pricing and risk models (in `config/`) to enable fixed‑price estimation

## Repository Structure

- `scripts/`
  - `enhanced_analysis.py` — main analyzer with CLI flags (`--pdf`, `--out`)
  - `setup_env.ps1` — create venv and install dependencies
  - `run_analysis.ps1` — helper wrapper to run the analyzer with parameters
  - `README.md` — analyzer usage docs
- `config/`
  - `pricing_config.json` — role rates, overhead, contingency, risk reserve, profit, milestones, LD cushion
  - `risk_model.json` — O/M/P & PERT parameters, category/priority risk multipliers, Monte Carlo settings
  - `module_map.json` — map requirement categories/tags to modules (Epics)
- `rfp_analysis/` — generated outputs after running (default location)
  - `sections/`, `sections_json/` — segmentation
  - `analysis_output/` — planning artifacts (requirements, Jira CSV, roles, phases, etc.)
- `RUNBOOK.md` — how to run in any folder; Jira import guidance
- `CONFIGURATION.md` — detailed config guide for pricing and risk models

## Quick Start

1) Place your RFP PDF at repo root (same level as `scripts/`).
2) Open PowerShell in `scripts/`.
3) One-time setup: `./setup_env.ps1`
4) Run the analyzer:
   - Default filename: `python enhanced_analysis.py`
     - Expects `..\ITN Solicitation Document.PDF`
   - Explicit paths: `python enhanced_analysis.py --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"`
   - Helper: `./run_analysis.ps1 -Pdf "..\MyRFP.pdf" -Out "..\rfp_analysis"`
   - CMD helper (no PowerShell): `scripts\run_analysis.cmd --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"`

## Outputs (Analyzer)

- `requirements_metadata.json` — per requirement: category, tags, technologies, LOE, priority, staffing, dependencies
- `project_plan.csv` — flat table for planning
- `jira_export.csv` — ready for Jira CSV import
- `tech_inventory.json` — technology rollup
- `category_summary.json` — category counts
- `roles.json`, `roles.csv` — role effort totals, skills, technologies
- `phase_staffing.json`, `phase_staffing.csv` — per-phase totals
- `rfp_analysis_report.md` — summary report

See `RUNBOOK.md` for more details.

## Packaging and Backup

To create a portable zip of the entire application (excluding the Python virtual environment), run from repo root in PowerShell:

```powershell
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$dest = "scripts/archive/$ts"; New-Item -ItemType Directory -Force -Path $dest | Out-Null
$zip = "$dest/Proposal-Responder-Cost-Estimator.zip"
$files = Get-ChildItem -Recurse -File | Where-Object { $_.FullName -notmatch "\\scripts\\venv\\" -and $_.FullName -notmatch "\\\.git\\" }
Compress-Archive -Path $files.FullName -DestinationPath $zip -Force
Write-Host "Created: $zip"
```

The smaller distribution bundle is also available as `RFP-Analyzer-Package.zip` in the repo root.

### Windows CMD helpers (no PowerShell required)

- Run analyzer: `scripts\run_analysis.cmd --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"`
- Create full zip backup: `scripts\package_full.cmd [optional_output.zip]`
- Publish to GitHub: `scripts\publish_github.cmd https://github.com/SyzygyBlue/proposal-responder-cost-estimator.git`

## Version Control and GitHub

Initialize git, commit, and push to a new GitHub repository:

```powershell
git init
git add .
git commit -m "Initial commit: Analyzer, configs, docs"
git branch -M main
git remote add origin https://github.com/SyzygyBlue/proposal-responder-cost-estimator.git
git push -u origin main
```

Make sure you have appropriate Git credentials configured (GitHub CLI, token, or credential manager).

## Estimation (Fixed-Price)

This repo includes configuration files under `config/` for pricing and risk modeling:

- `pricing_config.json` — rate card, overhead, contingency, risk reserve, profit, milestones, liquidated damages cushion
- `risk_model.json` — O/M/P, PERT, category/priority risk multipliers, Monte Carlo controls
- `module_map.json` — maps categories/tags to Epics (for WBS rollups)

See `CONFIGURATION.md` for a detailed explanation of each field and how to tune them.

> Note: A `cost_estimator.py` script can consume these configs together with analyzer outputs to produce cost breakdowns and quotes. If you’d like, we can add it next.

## Requirements

- Windows with PowerShell
- Python 3.8+

## License

TBD (add a license if publishing publicly).
