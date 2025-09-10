# Configuration Guide

This guide explains how to configure pricing, risk, and module mapping for the cost estimation workflow.

The configuration files reside in the `config/` directory:
- `pricing_config.json`
- `risk_model.json`
- `module_map.json`

All fields are documented below with examples and tuning guidance.

---

## pricing_config.json

Controls cost conversion, rates, overhead/contingency/reserve/profit, milestone schedule, and liquidated damages cushion.

```json
{
  "version": "1.0",
  "currency": "USD",
  "hours_per_day": 8,
  "rates": {
    "Project Manager": 140,
    "Business Analyst": 110,
    "NLP Engineer": 150,
    "Backend Engineer": 130,
    "Data Engineer": 130,
    "Integrations Engineer": 135,
    "DevOps/SRE": 140,
    "Frontend/UX": 120,
    "QA Engineer": 100
  },
  "overhead_pct": 0.15,
  "contingency_pct": 0.20,
  "risk_reserve_pct": 0.10,
  "profit_pct": 0.18,
  "liquidated_damages": {
    "enabled": true,
    "mode": "ratio_to_total_price",
    "ratio": 0.05,
    "notes": "Allocates 5% of the total price as a cushion for potential liquidated damages exposure."
  },
  "milestones": [
    { "name": "Discovery", "percent": 0.20 },
    { "name": "Build", "percent": 0.40 },
    { "name": "Hardening/UAT", "percent": 0.30 },
    { "name": "Final/Acceptance", "percent": 0.10 }
  ],
  "jira": {
    "project_key": "DORALBOT",
    "issue_type": "Task"
  }
}
```

- `currency`: display-only label for totals.
- `hours_per_day`: converts person-days to hours (e.g., 8).
- `rates`: hourly or daily rate card by role. If your rates are hourly, ensure the estimator uses hours. If daily, ensure consistent conversion.
- `overhead_pct`: multiplier for organizational overhead (licenses, admin, rent). Example 0.15 = 15%.
- `contingency_pct`: general contingency applied to direct cost; scale by risk appetite (e.g., 0.10–0.25).
- `risk_reserve_pct`: additional buffer on top of contingency for unknown unknowns.
- `profit_pct`: target profit margin added last.
- `liquidated_damages`:
  - `enabled`: include an LD cushion in the final price.
  - `mode`: currently `ratio_to_total_price` (apply as a percentage of final price).
  - `ratio`: fraction, e.g., 0.05 for 5%.
  - `notes`: optional rationale.
- `milestones`: name and percentage of the total price. Should sum to 1.0. You may override per deal; the estimator will validate.
- `jira`: default Jira project key and issue type for the analyzer’s CSV export.

---

## risk_model.json

Defines three-point estimation tuning, risk multipliers, and Monte Carlo settings.

```json
{
  "version": "1.0",
  "o_factor": 0.8,
  "min_floor_days": 1,
  "p_factors": {
    "base": 1.4,
    "category": {
      "integration": 1.6,
      "channels": 1.6,
      "document_parsing": 1.5,
      "security": 1.5,
      "analytics": 1.4,
      "nlp": 1.35,
      "workflow": 1.3,
      "infrastructure": 1.35,
      "accessibility": 1.35,
      "general": 1.25
    },
    "priority": {
      "must-have": 1.15,
      "should-have": 1.05,
      "nice-to-have": 1.0
    },
    "dependencies_step": 0.05,
    "external_systems_step": 0.05
  },
  "monte_carlo": {
    "enabled": false,
    "iterations": 5000,
    "distribution": "triangular",
    "seed": null,
    "confidence_targets": [0.5, 0.8, 0.9]
  }
}
```

- `o_factor`: Optimistic = MostLikely × `o_factor`.
- `min_floor_days`: minimum days for optimistic to avoid unrealistically low tasks.
- `p_factors.base`: general pessimistic multiplier.
- `p_factors.category`: per-category multipliers layering on top of base.
- `p_factors.priority`: increases P for must-have items.
- `dependencies_step`: add this increment to P per dependency.
- `external_systems_step`: add this increment to P per external integration (CRM, IVR, social, SharePoint).
- `monte_carlo`:
  - `enabled`: true/false. When true, the estimator generates P50/P80/P90.
  - `iterations`: number of draws (1k–10k typical).
  - `distribution`: `triangular` (O/M/P) or other supported types.
  - `seed`: integer for reproducibility; null uses a random seed.
  - `confidence_targets`: which quantiles to report (e.g., `[0.5, 0.8, 0.9]`).

---

## module_map.json

Maps requirement categories and tags to Epics/Modules for WBS rollups. This improves planning and reporting.

```json
{
  "version": "1.0",
  "modules": [
    {"name": "Chat Core", "categories": ["nlp", "localization"], "tags": ["language-understanding", "i18n", "sentiment"]},
    {"name": "Content & Data", "categories": ["data_integration", "document_parsing"], "tags": ["web-scraping", "file-ingestion"]},
    {"name": "Integrations", "categories": ["integration", "channels", "notifications"], "tags": ["crm", "ivr", "social", "sms"]},
    {"name": "Security & Compliance", "categories": ["security"], "tags": ["privacy", "audit"]},
    {"name": "Analytics & Telemetry", "categories": ["analytics"], "tags": ["reporting", "telemetry"]},
    {"name": "Accessibility & UX", "categories": ["accessibility"], "tags": ["wcag-2.1"]},
    {"name": "Infrastructure", "categories": ["infrastructure"], "tags": ["routing"]},
    {"name": "Enablement & PMO", "categories": ["enablement", "general"], "tags": ["training-support"]}
  ],
  "defaults": {
    "fallback_module": "Enablement & PMO"
  }
}
```

- Each module lists categories and tags; a requirement that matches any will be assigned to that module.
- `fallback_module`: used if no mapping matches.

---

## Best Practices for Tuning

- **Rates**: Keep rates and hours_per_day consistent (both hourly or both daily with consistent conversion).
- **Overhead vs Contingency vs Reserve**: Overhead = organizational burden; Contingency = known unknowns; Risk reserve = unknown unknowns / policy buffer.
- **Profit**: Apply after all other adders to ensure true net margin.
- **LD Cushion**: For more litigious agencies, increase `liquidated_damages.ratio` (e.g., 0.08–0.12).
- **Monte Carlo**: Enable for complex projects with high integration risk; use P80 or P90 pricing for fixed-price bids.
- **Milestones**: Align percentages with payment terms you can enforce; ensure earlier cashflow if working capital is tight.

---

## Where the Estimator Reads These

- `pricing_config.json`: conversion, rates, adders, milestones, LD.
- `risk_model.json`: three-point parameters and risk multipliers; optional Monte Carlo.
- `module_map.json`: epic assignment for WBS and cost rollups.

Adjust these files to fit each opportunity, then run the estimator (once implemented) to regenerate cost artifacts.
