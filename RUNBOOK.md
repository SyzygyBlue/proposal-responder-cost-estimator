# RFP Analyzer Runbook

This runbook describes how to take this package to any folder, point it at a new RFP PDF, and regenerate all planning artifacts (requirements, tech inventory, LOE, staffing, dependencies, Jira CSV, roles, and phase staffing).

## Contents
- scripts/enhanced_analysis.py
- scripts/requirements.txt
- scripts/setup_env.ps1
- scripts/README.md
- scripts/run_analysis.ps1
- RUNBOOK.md (this file)

## Prerequisites
- Windows with PowerShell
- Python 3.8+ on PATH (python --version)

## Quick Start (New RFP)
1) Place your RFP PDF in the same parent folder as the `scripts/` directory (repo root).
2) Open PowerShell in the `scripts/` folder.
3) One-time setup (creates and populates a venv):
   - `./setup_env.ps1`
4) Run the analyzer (Option A: default filename):
   - Put your PDF at `..\ITN Solicitation Document.PDF`
   - `python enhanced_analysis.py`

   Option B: explicit PDF and output paths:
   - `python enhanced_analysis.py --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"`

   Or use the helper script:
   - `./run_analysis.ps1 -Pdf "..\MyRFP.pdf" -Out "..\rfp_analysis"`

## Outputs
Artifacts are written under the output directory (default `..\rfp_analysis`):
- `sections/` and `sections_json/` — segmented sections
- `analysis_output/`
  - `requirements_metadata.json` — all requirements + analysis (category, tags, technologies, LOE, priority, staffing, dependencies)
  - `project_plan.csv` — flat plan with the same fields
  - `tech_inventory.json` — technology rollup + referencing requirement IDs
  - `category_summary.json` — category counts
  - `jira_export.csv` — Jira import CSV (Project Key default: DORALBOT)
  - `roles.json`, `roles.csv` — role totals, skills, technologies, categories, requirements
  - `phase_staffing.json`, `phase_staffing.csv` — per-phase person-days by role
- `rfp_analysis_report.md` — summary markdown report
- `analysis_error.log` — only created if an error occurs

## Jira Import (Optional)
- Import `jira_export.csv` via Jira Settings > System > External System Import > CSV.
- Map fields: Summary, Description, Priority (High/Medium/Low), Project (Project Key), Issue Type (Task/Story), Labels, Components, Original Estimate (hours), External ID.
- For “Blocks/Depends” issue links, run a second CSV import after Jira assigns issue keys. Ask to generate a links CSV if needed.

## Customization Points
All logic can be adjusted in `scripts/enhanced_analysis.py`:
- Categorization & tags: `_categorize_and_tag()`
- Technology inference: `_suggest_technologies()`
- Effort/LOE: `_estimate_loe()`
- Priority mapping: `_priority_for_requirement()`
- Staffing mixes: `_staffing_mix_for()`
- Dependencies: `_compute_dependencies()`
- Role skills: `role_skill_templates` (includes FastAPI, React/TypeScript, Kubernetes, Terraform/Bicep, Airflow/Prefect, Playwright)
- Phase allocation: `phase_split`
- PDF path defaults and CLI args: `if __name__ == "__main__":` section

## Troubleshooting
- PDF has no extractable text: Run OCR (not included here) before analysis.
- No outputs or errors: Check `scripts\rfp_analysis.log` and `..\rfp_analysis\analysis_error.log`.
- Wrong PDF path: Use `--pdf` and `--out` to override defaults.

## Clean Re-run
- Delete or archive the previous `..\rfp_analysis` directory (optional).
- Re-run with the new PDF path using the commands above.
