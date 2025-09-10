# RFP Analysis Tool

Enhanced analyzer for breaking down RFP documents into sections, extracting requirements, and generating planning artifacts (technologies, LOE, staffing, dependencies, Jira CSV, roles and phase staffing).

## Setup

1. Ensure you have Python 3.8+ installed
2. From this folder, create a virtual environment and install dependencies:
   ```powershell
   .\setup_env.ps1
   ```
3. Activate the virtual environment for your shell session:
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```

## Usage

Place your RFP PDF in the repo root.

Option A — default filename:
```powershell
python enhanced_analysis.py
```
The script expects `..\ITN Solicitation Document.PDF` by default.

Option B — explicit paths:
```powershell
python enhanced_analysis.py --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"
```

You may also use the helper script:
```powershell
./run_analysis.ps1 -Pdf "..\MyRFP.pdf" -Out "..\rfp_analysis"
```

## Output

Generated under the output folder (default `..\rfp_analysis`):
- `sections/` and `sections_json/`
- `analysis_output/`: key artifacts
  - `requirements_metadata.json`
  - `project_plan.csv`
  - `tech_inventory.json`
  - `category_summary.json`
  - `jira_export.csv`
  - `roles.json`, `roles.csv`
  - `phase_staffing.json`, `phase_staffing.csv`
- `rfp_analysis_report.md`
- `analysis_error.log` (on failure)

## Notes

- Tune categorization, LOE, priorities, staffing mixes, dependency rules, roles skills, and phase allocation in `enhanced_analysis.py`.
- Import `jira_export.csv` into Jira and optionally create Issue Links in a second pass.
