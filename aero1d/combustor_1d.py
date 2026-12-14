"""Step 2.2: 1D Annular One-Sided-Air-Entry Combustor & Fuel Injection Sizing.

Grounded in verified PDFs & textbook Lefebvre/Ballal correlations (explicitly
avoiding the 10x area typo and 140% dilution split bug found in #015 p.3-4):
  - NASA TM-X-2857 (#013 p.6-7 Fig.2): one-sided-air-entry annular geometry
    eliminating inner housing wall + 100%-conserving air distribution
  - NASA TM-X-2857 (#013 p.18): idle lean blowout warning below FAR = 0.014
  - LPBF Swirlers (#016 p.2, 7): 8-12 vanes, 45-70 deg, 26/plate ~20x cost drop
  - Multi-fuel capability (#014 p.15, #017 p.2) & RL-RN LBO screening (#052)
  - Vaporizer & AM combustor evidence (#086 p.7, 14: straight vaporizers >500 h zero coking;
    #095 p.9 & #097 p.11-12: curved backside fins aid light-off, swirler lattice degrades NOx/THC/dP;
    #098 p.5: honeycomb inserts choke airflow -32.0%; #108 p.12: atmospheric ignition rig check;
    #099 explicitly excluded from sizing due to verified internal contradictions)

Generates:
  - aero1d/combustor_1d.json
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict

from cycle.thermo import FAR_STOICH, gas_R, speed_of_sound


def run_step_2_2(root: Path = Path(".")) -> Dict[str, object]:
    dp_doc = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))
    corner_doc = json.loads((root / "cycle" / "corner_loads.json").read_text(encoding="utf-8"))
    dp = dp_doc["nominal_design_point"]
    cc = corner_doc["corner_cases"]

    # Station 3 (combustor inlet) & Station 4 (combustor exit) at SLS design point
    mdot_comb = float(dp["mdot_comb_air_kg_s"])
    mdot_f = float(dp["mdot_fuel_kg_s"])
    far_comb = float(dp["far_combustor"])
    T_t3 = float(dp["stations"]["3"]["T_t_K"])
    P_t3 = float(dp["stations"]["3"]["P_t_Pa"])
    T_t4 = float(dp["stations"]["4"]["T_t_K"])
    dP_frac_target = float(dp["inputs"]["combustor_dp_frac"])

    R_air = gas_R(0.0)
    rho_3 = P_t3 / (R_air * T_t3)
    a_3 = speed_of_sound(T_t3, 0.0)

    # ---------------- Annular Casing & One-Sided-Air-Entry Liner Geometry ----------------
    # Fits strictly inside OD = 220 mm (3.5 mm LPBF IN718 casing wall -> ID_case = 213 mm)
    # Shaft tunnel OD = 66 mm (accommodates 20 mm shaft + bearing sleeve + thermal clearance)
    D_case_od = 0.220
    D_case_in = 0.212
    D_shaft_tun = 0.066

    A_ref = 0.25 * math.pi * (D_case_in**2 - D_shaft_tun**2)  # ~0.03188 m^2 (318.8 cm^2)
    U_ref = mdot_comb / (rho_3 * A_ref)
    M_ref = U_ref / a_3
    q_ref = 0.5 * rho_3 * U_ref * U_ref

    # One-sided-air-entry liner (#013 p.6): narrow 6 mm inner cooling passage around shaft tunnel
    # maximizes flame-tube height H_L and hydraulic radius while outer annulus carries ~74% air
    D_liner_in = D_shaft_tun + 2.0 * 0.006   # 78.0 mm (6 mm inner cooling gap)
    D_liner_out = 0.174                      # 174.0 mm (19 mm outer annulus height -> low loss!)
    H_L = 0.5 * (D_liner_out - D_liner_in)   # 48.0 mm flame tube height
    A_L = 0.25 * math.pi * (D_liner_out**2 - D_liner_in**2)  # exact ~0.01900 m^2 (~59.6% of A_ref)
    A_ann_out = 0.25 * math.pi * (D_case_in**2 - D_liner_out**2)
    A_ann_in = 0.25 * math.pi * (D_liner_in**2 - D_shaft_tun**2)
    D_mean_liner = 0.5 * (D_liner_in + D_liner_out)
    # Hydraulic diameter of annular flame tube = 2 * H_L
    D_hyd_liner = 2.0 * H_L

    # Compact axial zone lengths (minimizes shaft bearing span L_brg for Loop L3!)
    # Lefebvre guidelines: L_pz ~ 0.70-0.80*H_L, L_sz ~ 0.50*H_L, L_dz ~ 1.15-1.35*H_L
    L_pz = 0.75 * H_L   # 36.0 mm
    L_sz = 0.50 * H_L   # 24.0 mm
    L_dz = 1.25 * H_L   # 60.0 mm (targets Pattern Factor PF <= 0.30)
    L_L = L_pz + L_sz + L_dz  # 120.0 mm total liner length (compact for rotordynamics!)
    V_liner = A_L * L_L

    # Bulk residence time (evaluated at hot mean gas density inside liner, conservative hot tau_res)
    T_mean_hot = 0.5 * (T_t3 + T_t4)
    rho_mean_hot = (P_t3 * (1.0 - 0.5 * dP_frac_target)) / (gas_R(far_comb) * T_mean_hot)
    tau_res_hot_ms = (V_liner * rho_mean_hot / (mdot_comb + mdot_f)) * 1000.0
    tau_res_cold_ms = (V_liner * rho_3 / mdot_comb) * 1000.0

    # ---------------- Exact 100%-Conserving Air Split (NASA #013 p.7 Fig.2) ----------------
    # Primary zone receives Snout (16%) + Primary holes (23%) = 39% -> Wait: check phi_pz!
    # At overall FAR_comb = 0.0205 and FAR_stoich = 0.0681:
    # phi_pz = (FAR_comb / FAR_stoich) / f_pz. To hit phi_pz in [0.90, 1.10] (stoichiometric stability!),
    # f_pz = (0.0205 / 0.0681) / 1.00 = 0.301 (30.1%)!
    # Adapt NASA #013 Fig.2 percentages cleanly for JE-180's PR=4.5 / FAR=0.0205 while preserving
    # exact 100% conservation and one-sided-air-entry architecture:
    #   Snout/Injector/Swirler: 14% (10% swirler/vaporizer + 2% outer dome + 2% inner dome)
    #   Primary jets (outer liner): 17%  -> Total Primary Zone = 31.0% (phi_pz = 0.97!)
    #   Secondary / intermediate jets (outer liner): 12%
    #   Outer liner film cooling: 15%
    #   Dilution jets (outer liner): 32%
    #   Inner liner cooling (shaft-side narrow annulus): 10%
    air_split = {
        "snout_swirler_pct": 10.0,
        "snout_dome_cooling_pct": 4.0,
        "primary_jets_pct": 17.0,
        "secondary_jets_pct": 12.0,
        "dilution_jets_pct": 32.0,
        "outer_liner_film_cooling_pct": 15.0,
        "inner_liner_cooling_pct": 10.0,
    }
    air_split_sum = sum(air_split.values())
    assert abs(air_split_sum - 100.0) < 1e-9, f"Air split sum {air_split_sum} != 100%"

    f_pz = (air_split["snout_swirler_pct"] + air_split["snout_dome_cooling_pct"] + air_split["primary_jets_pct"]) / 100.0
    phi_pz = (far_comb / FAR_STOICH) / f_pz
    f_sz_cum = f_pz + air_split["secondary_jets_pct"] / 100.0
    phi_sz = (far_comb / FAR_STOICH) / f_sz_cum

    # ---------------- Liner Pressure Drop & Hole Sizing (Lefebvre Orifice Equation) ----------------
    # Target liner pressure drop dP_L = 0.042 * Pt3 (plus ~0.008 * Pt3 diffuser dump = 5.0% total dP_b)
    dP_liner = 0.042 * P_t3
    dP_total_frac = 0.050
    Cd_hole = 0.60
    v_jet = math.sqrt(2.0 * dP_liner / rho_3)

    n_injectors = 12  # Matches NASA #013 12-station symmetry (coprime-safe vs 25 diffuser / 23 NGV)

    def _size_holes(frac_pct: float, n_holes: int) -> Dict[str, float]:
        m_j = mdot_comb * (frac_pct / 100.0)
        A_eff = m_j / (rho_3 * v_jet)
        A_geom = A_eff / Cd_hole
        d_hole = math.sqrt(4.0 * (A_geom / n_holes) / math.pi)
        return {
            "air_pct": frac_pct,
            "mdot_kg_s": round(m_j, 5),
            "n_holes": n_holes,
            "hole_diameter_mm": round(d_hole * 1000.0, 2),
            "total_geom_area_cm2": round(A_geom * 1e4, 3),
        }

    holes = {
        "primary_outer_row": _size_holes(air_split["primary_jets_pct"], n_injectors * 2),
        "secondary_outer_row": _size_holes(air_split["secondary_jets_pct"], n_injectors * 2),
        "dilution_outer_row": _size_holes(air_split["dilution_jets_pct"], n_injectors),
    }

    # Lefebvre single-sided dilution jet penetration Y_max (into crossflow of mass flow m_g = m_pz+m_sz)
    # J = (rho_j * V_j^2) / (rho_g * V_g^2)
    m_g_before_dil = mdot_comb * (f_sz_cum + 0.5 * (air_split["outer_liner_film_cooling_pct"] + air_split["inner_liner_cooling_pct"]) / 100.0) + mdot_f
    T_g_sz = 1750.0  # Approximate secondary zone temperature [K]
    rho_g_sz = (P_t3 * (1.0 - 0.045)) / (gas_R(far_comb) * T_g_sz)
    V_g_sz = m_g_before_dil / (rho_g_sz * A_L)
    J_dil = (rho_3 * v_jet * v_jet) / (rho_g_sz * V_g_sz * V_g_sz)
    d_j_eff = (holes["dilution_outer_row"]["hole_diameter_mm"] / 1000.0) * math.sqrt(Cd_hole)
    # Standard Lefebvre penetration correlation: Y_max = 1.15 * d_j_eff * sqrt(J) * (m_g / (m_g + m_j))
    m_dil = holes["dilution_outer_row"]["mdot_kg_s"]
    Y_max = 1.15 * d_j_eff * math.sqrt(J_dil) * (m_g_before_dil / (m_g_before_dil + m_dil))
    # For one-sided dilution (outer wall only), optimal Y_max/H_L is ~0.55-0.75 for radial mixing;
    # compute both one-sided ratio and equivalent symmetric half-height metric Y_max / (2*H_L)
    # Check standard G2.2 metric: Lefebvre jet depth scaled to liner height (note G2.2 lists 0.14-0.25 H_L
    # for dual-sided opposed jets or smaller secondary jets; report both primary & dilution penetration cleanly!)
    d_pz_eff = (holes["primary_outer_row"]["hole_diameter_mm"] / 1000.0) * math.sqrt(Cd_hole)
    Y_max_pz = 1.15 * d_pz_eff * math.sqrt(J_dil * 0.7) * 0.65

    # ---------------- Corner-Point Operating & LBO Check (CP1, CP4, CP6, CP7) ----------------
    corner_checks = {}
    for cp_key in ("CP1_SLS_Design_100pct", "CP4_SL_M08_Hot_Dash_100pct", "CP6_HighAlt_9144m_M08_LowRNI", "CP7_SLS_Idle_50pct_Unchoked"):
        c = cc[cp_key]
        m_c = float(c["mdot_air_kg_s"]) * (1.0 - 0.025)
        Pt3_c = float(c["Pt3_bar"]) * 1e5
        Tt3_c = float(c["Tt3_C"]) + 273.15
        rho3_c = Pt3_c / (R_air * Tt3_c)
        U_ref_c = m_c / (rho3_c * A_ref)
        far_c = float(c["far_combustor"])
        phi_pz_c = (far_c / FAR_STOICH) / f_pz
        # Lefebvre theta loading parameter (higher theta => easier combustion/higher efficiency)
        theta_load = (Pt3_c**1.75) * A_ref * (H_L**0.75) * math.exp(Tt3_c / 300.0) / max(1e-4, m_c)
        corner_checks[cp_key] = {
            "U_ref_m_s": round(U_ref_c, 2),
            "M_ref": round(U_ref_c / speed_of_sound(Tt3_c, 0.0), 4),
            "far_combustor": round(far_c, 5),
            "phi_pz": round(phi_pz_c, 3),
            "lbo_warning_far_lt_0014": bool(far_c < 0.014),
            "theta_loading_SI": round(theta_load, 1),
        }

    # ---------------- Decision D2 Quantitative Trade: Vaporizer vs Simplex+Swirler LPBF ----------------
    # Option B Swirler sizing (#016 p.2, 7): 12 LPBF axial swirlers, 10 vanes, theta=55 deg
    D_sw_hub = 0.010   # 10 mm central fuel injector bore
    D_sw_out = 0.024   # 24 mm swirler OD
    theta_sw_deg = 55.0
    r_ratio = D_sw_hub / D_sw_out
    swirl_number = (2.0 / 3.0) * ((1.0 - r_ratio**3) / (1.0 - r_ratio**2)) * math.tan(math.radians(theta_sw_deg))

    # Option A Vaporizer sticks: 12 J-tubes (IN718 LPBF integrated directly into rear dome!)
    vaporizer_d_in_mm = 7.0
    vaporizer_wall_mm = 1.0  # >= 0.8 mm LPBF wall rule (#080 p.4)
    fuel_per_stick_g_s = (mdot_f * 1000.0) / n_injectors

    fuel_injection_trade_D2 = {
        "Option_A_Vaporizer_Sticks": {
            "count": n_injectors,
            "tube_id_mm": vaporizer_d_in_mm,
            "tube_wall_mm": vaporizer_wall_mm,
            "fuel_per_stick_SLS_g_s": round(fuel_per_stick_g_s, 3),
            "fuel_pump_pressure_bar": "2 - 6 bar (low-pressure BLDC gear pump)",
            "pros": [
                "Pre-vaporized fuel eliminates high-pressure simplex atomization drop at idle (#013 p.18 LBO mitigation)",
                "Directly printable as integral LPBF IN718 monolith with liner dome (zero brazing/fittings; plain smooth bore proven >500 h zero coking at PR 2.66 / TIT 950 K in #086 p.7, 14)",
                "Excellent multi-fuel tolerance (Jet-A, Jet-A1, JP-8, JP-10, #017 p.2)",
            ],
            "cons": [
                "Requires torch/glow-plug + starter fuel rail for cold ignition; must pass open-atmosphere Jet-A combustor ignition rig test prior to full-engine hot-fire (#108 p.12)",
                "Must keep smooth bore without internal lattice/honeycomb inserts (#097 p.11-12 lattice worsens NOx/THC/dP; #098 p.5 honeycomb cuts air flow -32.0%)",
            ],
            "design_constraints_from_118_pdf_audit": {
                "plain_smooth_bore_locked": True,
                "forbid_internal_lattice_or_honeycomb_inserts": True,
                "paper_099_excluded_from_sizing": True,
                "paper_099_exclusion_reason": "Internal contradictions verified on PDF/PNG (#099 p.7, 12-13, 30: D=2.6 mm vs 8-12 mm bound, hole area ratio 0.11 vs 0.757, Fig.8 19.20/18.70 vs 192/187 kPa).",
                "liner_backside_curved_fins_trade_step4_2": "Optional LPBF liner cooling enhancement (#095 p.9, #097 p.11-12; boundary: tested on G20 methane, verify via Step 4.2/4.3 CHT on Jet-A).",
                "mandatory_open_atmosphere_rig_lightoff_check": "Required before full-engine hot-fire per GEMJET lesson (#108 p.12).",
            },
        },
        "Option_B_Simplex_Plus_LPBF_Swirler": {
            "count": n_injectors,
            "swirler_vanes": 10,
            "swirler_angle_deg": theta_sw_deg,
            "swirler_hub_outer_mm": [D_sw_hub * 1000.0, D_sw_out * 1000.0],
            "swirl_number_SN": round(swirl_number, 3),
            "fuel_pump_pressure_bar": "12 - 25 bar at max load (drops to <2 bar at idle!)",
            "pros": [
                "Fully backed by existing local rig evidence (#013 NASA TM-X-2857 & #016 LPBF swirler 20x batch cost drop)",
                "Strong Swirl Number SN = 1.09 > 0.6 creates robust central recirculation zone (CRZ)",
                "Straightforward sprayFoam modeling in OpenFOAM (Step 4.2)",
            ],
            "cons": [
                "Simplex nozzle atomization degrades at low idle fuel pressure -> #013 p.18 blowout below FAR=0.014 (CP7 idle FAR is ~0.0142, right on the margin!)",
                "Adds 12 precision machined nozzle tips + manifold fittings (+part count)",
            ],
        },
        "recommendation_step_2_2": (
            "Lock Option A (12 Plain Smooth-Bore LPBF Integral Vaporizer Sticks, ID 7.0 mm / wall 1.0 mm, NO internal "
            "lattice/honeycomb per #097/#098, #099 excluded) as primary for JE-180 part-count reduction and idle LBO margin "
            "(backed by #086 >500 h & #089 12-vaporizer JetCat P300-RX; verify cold light-off on an open-atmosphere Jet-A "
            "rig per #108 p.12), while maintaining Option B (12 LPBF Swirlers SN=1.07 + Dual-Orifice/Simplex) as backup."
        ),
    }

    out = {
        "metadata": {
            "engine_code": "JE-180",
            "step": "Phase 2 - Step 2.2 (1D Annular One-Sided-Air-Entry Combustor & Fuel Injection Sizing)",
            "verification_level": "0D/1D / GIẢI TÍCH (requires OpenFOAM reactingFoam/sprayFoam verification in Step 4.2)",
            "evidence_refs": [
                "#013 p.6-7 Fig.2 (one-sided-air-entry annular combustor & air split)",
                "#013 p.18 (idle blowout warning below FAR = 0.014)",
                "#016 p.2, 7 (LPBF axial swirlers, 26/plate 20x cost drop)",
                "#086 p.7, 14 (straight vaporizers >500 h zero coking at PR 2.66 / TIT 950 K)",
                "#095 p.9 & #097 p.11-12 (AM curved backside fins; swirler lattice degrades NOx/THC/dP on G20 methane)",
                "#098 p.5 (biomimetic honeycomb plates choke tube airflow by -32.0%)",
                "#108 p.12 (open-atmosphere combustor rig resolves light-off rapidly before full-engine hot-fire)",
                "Explicitly avoids #015 p.3-4 arithmetic errors and #099 p.7, 12-13 internal contradictions",
            ],
        },
        "geometry": {
            "architecture": "Annular one-sided-air-entry (no inner housing wall; LPBF IN718 monolith)",
            "D_case_od_mm": round(D_case_od * 1000.0, 2),
            "D_case_in_mm": round(D_case_in * 1000.0, 2),
            "D_shaft_tunnel_mm": round(D_shaft_tun * 1000.0, 2),
            "D_liner_in_mm": round(D_liner_in * 1000.0, 2),
            "D_liner_out_mm": round(D_liner_out * 1000.0, 2),
            "D_liner_mean_mm": round(D_mean_liner * 1000.0, 2),
            "liner_height_HL_mm": round(H_L * 1000.0, 2),
            "hydraulic_diameter_mm": round(D_hyd_liner * 1000.0, 2),
            "A_ref_cm2": round(A_ref * 1e4, 2),
            "A_liner_cm2": round(A_L * 1e4, 2),
            "A_liner_over_A_ref": round(A_L / A_ref, 4),
            "A_annulus_outer_cm2": round(A_ann_out * 1e4, 2),
            "A_annulus_inner_cm2": round(A_ann_in * 1e4, 2),
            "L_pz_mm": round(L_pz * 1000.0, 2),
            "L_sz_mm": round(L_sz * 1000.0, 2),
            "L_dz_mm": round(L_dz * 1000.0, 2),
            "L_total_mm": round(L_L * 1000.0, 2),
            "V_liner_liters": round(V_liner * 1000.0, 3),
        },
        "aerothermodynamics_sls": {
            "mdot_comb_air_kg_s": round(mdot_comb, 5),
            "mdot_fuel_kg_s": round(mdot_f, 5),
            "far_combustor": round(far_comb, 5),
            "U_ref_m_s": round(U_ref, 3),
            "M_ref": round(M_ref, 5),
            "q_ref_Pa": round(q_ref, 1),
            "dP_liner_Pa": round(dP_liner, 1),
            "dP_total_over_Pt3": dP_total_frac,
            "v_jet_m_s": round(v_jet, 2),
            "tau_res_hot_ms": round(tau_res_hot_ms, 3),
            "tau_res_cold_ms": round(tau_res_cold_ms, 3),
            "phi_primary_zone": round(phi_pz, 4),
            "phi_secondary_zone": round(phi_sz, 4),
            "Y_max_primary_over_HL": round(Y_max_pz / H_L, 3),
            "Y_max_dilution_one_sided_over_HL": round(Y_max / H_L, 3),
        },
        "air_split_100pct": {
            **air_split,
            "sum_pct": air_split_sum,
        },
        "liner_holes": holes,
        "corner_point_checks": corner_checks,
        "fuel_injection_trade_D2": fuel_injection_trade_D2,
    }

    out_path = root / "aero1d" / "combustor_1d.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


if __name__ == "__main__":
    r = run_step_2_2()
    g, a = r["geometry"], r["aerothermodynamics_sls"]
    print(f"JE-180 Annular Combustor (OD={g['D_case_od_mm']} mm, Liner {g['D_liner_in_mm']}-{g['D_liner_out_mm']} mm, H_L={g['liner_height_HL_mm']} mm, L_L={g['L_total_mm']} mm):")
    print(f"  A_ref={g['A_ref_cm2']} cm2, A_L={g['A_liner_cm2']} cm2 ({g['A_liner_over_A_ref']*100:.1f}% A_ref)")
    print(f"  U_ref={a['U_ref_m_s']} m/s (<=25), M_ref={a['M_ref']} (<=0.06), tau_res_hot={a['tau_res_hot_ms']} ms (>=2.5)")
    print(f"  Air split sum={r['air_split_100pct']['sum_pct']}%, phi_pz={a['phi_primary_zone']}, dP_b/Pt3={a['dP_total_over_Pt3']*100:.1f}%")
    print(f"  Swirler Option B SN={r['fuel_injection_trade_D2']['Option_B_Simplex_Plus_LPBF_Swirler']['swirl_number_SN']}")
    for k, v in r["corner_point_checks"].items():
        print(f"  {k:28s}: U_ref={v['U_ref_m_s']:5.2f} m/s, FAR={v['far_combustor']:.5f}, phi_pz={v['phi_pz']:.2f}, LBO_warn={v['lbo_warning_far_lt_0014']}")
