import argparse
import json
import csv
import math
import os
from pathlib import Path
from collections import defaultdict

# Simple helpers

def load_json(p: Path, default=None):
    if not p.exists():
        return {} if default is None else default
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)

def ensure_dir(p: Path):
    p.mkdir(parents=True, exist_ok=True)


def match_module(category: str, tags: list, module_map: dict) -> str:
    mods = module_map.get('modules', [])
    category = (category or '').lower()
    tagset = set((tags or []))
    for m in mods:
        m_cats = set([c.lower() for c in m.get('categories', [])])
        m_tags = set(m.get('tags', []))
        if (category and category in m_cats) or (tagset & m_tags):
            return m.get('name')
    return module_map.get('defaults', {}).get('fallback_module', 'General')


def estimate_oppe(M_days: float, req: dict, risk: dict) -> tuple:
    # Optimistic
    o_factor = float(risk.get('o_factor', 0.8))
    min_floor = int(risk.get('min_floor_days', 1))
    O = max(min_floor, math.floor(M_days * o_factor))
    # Pessimistic multipliers
    pf = risk.get('p_factors', {})
    base = float(pf.get('base', 1.4))
    cat_mults = pf.get('category', {})
    pr_mults = pf.get('priority', {})
    dep_step = float(pf.get('dependencies_step', 0.05))
    ext_step = float(pf.get('external_systems_step', 0.05))

    a = req.get('analysis', {})
    cat = (a.get('category') or '').lower()
    pr = (a.get('priority') or 'should-have').lower()
    deps = a.get('dependencies', []) or []
    techs = a.get('technologies', []) or []

    # crude external systems count
    ext_keywords = ['CRM connector', 'Twilio', 'WhatsApp', 'Facebook', 'Instagram', 'SharePoint']
    ext_count = sum(1 for t in techs for k in ext_keywords if k.lower() in t.lower())

    p_mult = base
    p_mult *= float(cat_mults.get(cat, 1.0))
    p_mult *= float(pr_mults.get(pr, 1.0))
    p_mult *= (1.0 + len(deps) * dep_step)
    p_mult *= (1.0 + ext_count * ext_step)

    P = max(min_floor, math.ceil(M_days * p_mult))

    # Expected via PERT
    E = (O + 4 * M_days + P) / 6.0
    return O, P, E


def main():
    parser = argparse.ArgumentParser(description='Cost estimator for RFP analysis outputs.')
    parser.add_argument('--analysis-root', default=str(Path(__file__).parent.parent / 'rfp_analysis'), help='Path to rfp_analysis root folder')
    parser.add_argument('--pricing', default=str(Path(__file__).parent.parent / 'config' / 'pricing_config.json'))
    parser.add_argument('--risk', default=str(Path(__file__).parent.parent / 'config' / 'risk_model.json'))
    parser.add_argument('--modules', default=str(Path(__file__).parent.parent / 'config' / 'module_map.json'))
    parser.add_argument('--class-overrides', default=None, help='CSV of requirement classification overrides')
    args = parser.parse_args()

    root = Path(args.analysis_root)
    analysis_dir = root / 'analysis_output'
    out_dir = root / 'estimation_output'
    ensure_dir(out_dir)

    # Load inputs
    reqs = load_json(analysis_dir / 'requirements_metadata.json').get('requirements', [])
    roles_json = load_json(analysis_dir / 'roles.json')
    phases_json = load_json(analysis_dir / 'phase_staffing.json')
    pricing = load_json(Path(args.pricing))
    risk = load_json(Path(args.risk))
    module_map = load_json(Path(args.modules))

    hours_per_day = int(pricing.get('hours_per_day', 8))
    rates = pricing.get('rates', {})

    # Build WBS rows
    wbs_rows = []
    cost_rows = []

    for r in reqs:
        a = r.get('analysis', {})
        category = a.get('category')
        tags = a.get('tags', []) or []
        loe = a.get('loe', {}) or {}
        M_days = float(loe.get('effort_person_days') or 0)
        if M_days <= 0:
            continue
        O, P, E = estimate_oppe(M_days, r, risk)
        staffing = a.get('staffing', []) or []
        module = match_module(category, tags, module_map)
        # Scale staffing by E/M to apply risk-adjusted expected effort
        scale = E / M_days if M_days > 0 else 1.0
        for s in staffing:
            role = s.get('role')
            role_days = float(s.get('effort_person_days') or 0) * scale
            role_hours = role_days * hours_per_day
            rate = float(rates.get(role, 0))
            direct_cost = role_hours * rate
            wbs_rows.append({
                'requirement_id': r.get('id'),
                'module': module,
                'role': role,
                'O_days': O,
                'M_days': M_days,
                'P_days': P,
                'E_days': round(E, 2),
                'E_hours': round(role_hours, 2),
                'rate': rate,
                'direct_cost': round(direct_cost, 2)
            })

    # Aggregate cost by module and role
    agg = defaultdict(lambda: {'E_hours': 0.0, 'E_days': 0.0, 'direct_cost': 0.0})
    total_direct = 0.0
    for row in wbs_rows:
        key = (row['module'], row['role'])
        agg[key]['E_hours'] += row['E_hours']
        agg[key]['E_days'] += row['E_days']
        agg[key]['direct_cost'] += row['direct_cost']
        total_direct += row['direct_cost']

    # Pricing adders
    overhead_pct = float(pricing.get('overhead_pct', 0.0))
    contingency_pct = float(pricing.get('contingency_pct', 0.0))
    risk_reserve_pct = float(pricing.get('risk_reserve_pct', 0.0))
    profit_pct = float(pricing.get('profit_pct', 0.0))

    overhead = total_direct * overhead_pct
    subtotal1 = total_direct + overhead
    contingency = subtotal1 * contingency_pct
    subtotal2 = subtotal1 + contingency
    risk_reserve = subtotal2 * risk_reserve_pct
    subtotal3 = subtotal2 + risk_reserve
    profit = subtotal3 * profit_pct
    before_ld = subtotal3 + profit

    ld_cfg = pricing.get('liquidated_damages', {})
    ld_amount = 0.0
    if ld_cfg.get('enabled') and ld_cfg.get('mode') == 'ratio_to_total_price':
        ratio = float(ld_cfg.get('ratio', 0.0))
        # apply LD cushion on top
        ld_amount = before_ld * ratio
    total_price = before_ld + ld_amount

    # Milestones
    milestones_conf = pricing.get('milestones', [])
    milestones = []
    for m in milestones_conf:
        name = m.get('name')
        pct = float(m.get('percent', 0.0))
        milestones.append({'name': name, 'percent': pct, 'amount': round(total_price * pct, 2)})

    # Write outputs
    # 1) wbs.csv
    with open(out_dir / 'wbs.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['requirement_id', 'module', 'role', 'O_days', 'M_days', 'P_days', 'E_days', 'E_hours', 'rate', 'direct_cost'])
        for row in wbs_rows:
            w.writerow([row['requirement_id'], row['module'], row['role'], row['O_days'], row['M_days'], row['P_days'], row['E_days'], row['E_hours'], row['rate'], row['direct_cost']])

    # 2) cost_breakdown.csv
    with open(out_dir / 'cost_breakdown.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['module', 'role', 'E_days', 'E_hours', 'direct_cost'])
        for (module, role), vals in sorted(agg.items()):
            w.writerow([module, role, round(vals['E_days'], 2), round(vals['E_hours'], 2), round(vals['direct_cost'], 2)])

    # 3) quote_summary.csv
    with open(out_dir / 'quote_summary.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['metric', 'amount'])
        w.writerow(['direct_cost', round(total_direct, 2)])
        w.writerow(['overhead', round(overhead, 2)])
        w.writerow(['contingency', round(contingency, 2)])
        w.writerow(['risk_reserve', round(risk_reserve, 2)])
        w.writerow(['profit', round(profit, 2)])
        w.writerow(['liquidated_damages', round(ld_amount, 2)])
        w.writerow(['total_price', round(total_price, 2)])

    # 4) milestones.csv
    with open(out_dir / 'milestones.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['name', 'percent', 'amount'])
        for m in milestones:
            w.writerow([m['name'], m['percent'], m['amount']])

    # 5) financial_model.json
    with open(out_dir / 'financial_model.json', 'w', encoding='utf-8') as f:
        json.dump({
            'inputs': {
                'pricing_config': pricing,
                'risk_model': risk,
                'module_map': module_map
            },
            'totals': {
                'direct_cost': round(total_direct, 2),
                'overhead': round(overhead, 2),
                'contingency': round(contingency, 2),
                'risk_reserve': round(risk_reserve, 2),
                'profit': round(profit, 2),
                'liquidated_damages': round(ld_amount, 2),
                'total_price': round(total_price, 2)
            },
            'milestones': milestones
        }, f, ensure_ascii=False, indent=2)

    print(f"Wrote estimation outputs to: {out_dir}")


if __name__ == '__main__':
    main()
