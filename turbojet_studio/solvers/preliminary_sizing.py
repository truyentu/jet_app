"""First-pass SI sizing. Coefficients are screening assumptions, not test results."""
from math import cos, gcd, pi, radians, sqrt, tan

from ..core.parameter_policy import SolvePolicy
from ..catalogs import DEFAULT_CATALOG
from .compressor_diffuser_1d import _static_from_total_M_air
from .cycle_thermo_cht import R_AIR, size_cycle_for_target_thrust


def packaging_warnings(v):
    od = v["OD_max_m"]
    checks = {"D_case_in_m": od - max(0.0025, 0.025 * od), "D2_imp_m": od}
    if v["D_liner_out_m"] + 0.004 >= v["D_case_in_m"]:
        checks["D_liner_out_m"] = v["D_case_in_m"] - 0.004
    return [f"{k}={v[k]:.6g} m exceeds packaging limit {limit:.6g} m (OD_max_m={od:.6g} m)"
            for k, limit in checks.items() if v[k] > limit]


def _coprime(target, low, high, *others):
    return min((i for i in range(low, high + 1) if all(gcd(i, int(j)) == 1 for j in others)),
               key=lambda i: abs(i - target))


class PreliminarySizingEngine:
    def __init__(self, graph, catalog_repository=DEFAULT_CATALOG):
        self.catalog_repository = catalog_repository
        self.graph = graph

    def size(self, draft, policy=SolvePolicy()):
        """Return the seed values for a sparse blank-sheet draft."""
        from ..core.design_factory import DesignFactory
        from ..core.design_draft import DesignMode
        if draft.mode != DesignMode.BLANK_SHEET or draft.missing_mandatory_requirements():
            raise ValueError("Complete blank-sheet draft required")
        factory = DesignFactory(self.graph)
        inputs = factory._validate(draft.inputs)
        values, _ = factory._initial_values(inputs["F_sls_target_N"])
        values.update(inputs)
        values.update(self.propose(values, SolvePolicy(policy.locked_keys | inputs.keys(),
                                                        policy.optimizer_keys, policy.allow_auto_sizing)))
        return values

    def propose(self, values, policy=SolvePolicy()):
        if not policy.allow_auto_sizing:
            return {}
        v = dict(values)
        changes = {}

        def setv(k, value):
            if k not in policy.protected_keys:
                limits = self.graph.parameters[k].valid_range
                if limits:
                    value = max(limits[0], min(limits[1], value))
                v[k] = changes[k] = value
            return v[k]

        target = v["F_sls_target_N"]
        keys = ("alt_m M0 delta_T_isa_K pi_inlet PR_c eta_c_is eta_b combustor_dp_frac "
                "combustor_heat_loss_frac fuel_lhv_J_kg fuel_type Tt4_K eta_t_is eta_m P_elec_W "
                "secondary_air_bleed_frac bearing_lube_fuel_frac nozzle_discharge_coeff "
                "tailpipe_pt_recovery cht_coupling_enabled D2_imp_m stator_thermal_break_m").split()
        # First pass without heat transfer or offtake. Close the diameter-dependent
        # thermal network and generator load with two additional cycle evaluations.
        setv("P_elec_W", 0.)
        guess = target / 500.
        for step in range(3):
            kw = {k: v[k] for k in keys}
            kw["nozzle_eff"] = v["nozzle_velocity_coeff_Cv"] ** 2
            if not step:
                kw["cht_coupling_enabled"] = False
            c = size_cycle_for_target_thrust(target_thrust_N=target, mdot_guess=guess, cycle_kwargs=kw)
            guess = c["mdot_air_kg_s"]
            if step < 2:
                setv("P_elec_W", 0.006 * c["W_c_W"])
            # Euler work with slip and backsweep, and Q/(pi D2^2 U2/4) flow coefficient.
            q = guess * R_AIR * c["Tt2_K"] / c["Pt2_Pa"]
            _, _, rho1, c1 = _static_from_total_M_air(c["Tt2_K"], c["Pt2_Pa"], v["M1_axial"])
            dh = c["W_c_W"] / guess
            cm = c1 * (0.95 if v["comp_diffuser_type"] == "pipe" else 0.6)
            swirl = cm * tan(radians(abs(v["backsweep_deg"])))
            u2 = (swirl + sqrt(swirl**2 + 4 * dh / 0.90)) / 2
            psi = dh / u2**2
            phi = 0.115 + 0.025 * (psi - 0.65)
            # Leave room for the minimum resolvable balance eccentricity G/omega.
            grade = 1. if v["iso1940_balance_grade"] == "G1_0" else 2.5
            balance_limit = grade * 1000 / self.graph.parameters["iso1940_e_per_G25_um"].valid_range[0]
            rpm_limit = self.graph.parameters["N_des_rpm"].valid_range[1] * pi/30
            # Reserve overspeed margin under the selected spindle family speed envelope.
            if v["bearing_arch_type"]=="hybrid_ceramic_angular_contact_2brg":
                hub_guess = .39*sqrt(4*guess/(.97*pi*rho1*c1*(1-.39**2)))
                bore_floor = (.68 if v["shaft_architecture"]=="solid_shaft_small_micro" else .46)*hub_guess
                ratings = [b.dmN_max/(500*(b.bore_d_m+b.outer_D_m)) for b in self.catalog_repository.bearings
                           if b.kind=="Si3N4" and b.bore_d_m>=bore_floor]
                if ratings:
                    rpm_limit = min(rpm_limit,max(ratings)*pi/30*100/v["N_overspeed_qual_pct"])
            d2 = setv("D2_imp_m", max(sqrt(4*q / (pi*phi*u2)), 2.15*u2 / min(balance_limit, rpm_limit),
                                       self.graph.parameters["D4_diff_max_m"].valid_range[0] / 1.25))
        for k in ("T0_K P0_Pa Tt2_K Pt2_Pa Tt3_K Pt3_Pa Pt4_Pa Tt5_K Pt5_Pa "
                  "W_t_W W_c_W mdot_air_kg_s A9_geom_m2 nozzle_area_eff_m2 far_combustor").split():
            setv(k, c[k])
        setv("mdot_turb_kg_s", c["mdot_t"])
        omega = 2 * u2 / d2
        setv("N_des_rpm", omega * 30 / pi)
        eye = 4 * guess / (0.97 * pi * rho1 * c1)
        hub = setv("D1h_imp_m", 0.39 * sqrt(eye / (1 - 0.39**2)))
        tip = setv("D1t_imp_m", sqrt(hub**2 + eye))
        z = setv("Z_imp_main", round(pi * (tip + hub) / (0.29 * d2)))
        zs = setv("Z_imp_splitter", z)
        setv("Z_diff_vanes", 0 if v["comp_diffuser_type"] == "vaneless" else
             _coprime(1.25 * (z + zs), 17, 40, z + zs))
        setv("diffuser_vane_length_LB_m", 0.39 * d2 / cos(radians(44)))
        if v["inlet_arch_type"] in ("s_duct_submerged", "flush_naca_missile"):
            if not v["s_duct_offset_to_d1_ratio"]:
                setv("s_duct_offset_to_d1_ratio", 0.6)
        if v["comp_diffuser_type"] == "pipe":
            setv("pipe_diffuser_div_angle_2theta_deg", 7.)

        # Turbine stage loading, exit triangle and radial exducer continuity.
        work = c["W_t_W"] / c["mdot_t"]
        um = sqrt(work / 1.16)
        mean = setv("D_turb_mean_m", 2 * um / omega)
        setv("M5_abs_exit", 0.83 * omega * mean / (2 * sqrt(1.33 * R_AIR * c["Tt5_K"])))
        axial = v["turbine_arch_type"] == "axial_1stage"
        struts = v["n_exhaust_struts"]
        ngv = setv("Z_ngv_vanes", _coprime(pi * mean / max(0.009, 0.14 * mean), 11, 47, struts))
        setv("Z_rotor_blades", _coprime(1.36 * ngv if axial else 13, 9, 67, ngv, struts))
        if not axial:
            mixed = v["turbine_arch_type"] == "mixed_flow_1stage"
            ratio = setv("rad_U4_over_C0", 0.64 if mixed else 0.68)
            d4 = 2 * ratio * sqrt(2 * work / v["eta_t_is"]) / omega
            h = setv("rad_D5_hub_over_tip", 0.40 if mixed else 0.38)
            q5 = c["mdot_t"] * R_AIR * c["Tt5_K"] / c["Pt5_Pa"]
            setv("rad_D5_exducer_tip_over_D4", sqrt(4*q5 / (pi*(1-h*h)*0.65*um)) / d4)
            setv("rad_alpha4_nozzle_deg", 65. if mixed else 72.)
            setv("rad_backface_scallop_ratio", 0.85)

        # Shaft torsion lower bound plus bending stiffness allowance and bearing package.
        solid = v["shaft_architecture"] == "solid_shaft_small_micro"
        torque = c["W_t_W"] / omega
        bore = setv("bearing_bore_d_m", max((16 * torque / (pi * 45e6))**(1/3), (0.68 if solid else 0.46) * hub))
        max_od = v["D_shaft_tunnel_m"]-.002 if "D_shaft_tunnel_m" in policy.protected_keys else .095
        bearing = self.catalog_repository.bearing_for(v,policy.protected_keys,min_bore=bore,max_od=max_od).component
        if bearing:
            bore = setv("bearing_bore_d_m",bearing.bore_d_m)
        outer = setv("bearing_outer_D_m", bearing.outer_D_m if bearing else 2.1*bore)
        shaft = setv("shaft_hollow_od_m", bore if solid else max(1.8*bore, 0.29*d2))
        setv("shaft_hollow_id_m", 0. if solid else shaft - 2 * max(0.0015, 0.085 * shaft))
        tunnel = setv("D_shaft_tunnel_m", max(outer + 0.005, shaft + 0.085*d2))
        setv("mount_stiffness_radial_N_m", 3.8e8 * bore)
        setv("mount_damping_radial_Ns_m", 22000 * bore)
        load = setv("bearing_dynamic_C_N", 26e6 * bore**2)
        setv("bearing_preload_wave_spring_N", 0.012 * load)
        setv("comp_balance_seal_radius_m", max(bore, 0.23*d2))
        setv("turb_rim_seal_radius_m", max(bore, 0.31*mean))
        setv("turb_overhang_m", 0.21 * mean)
        setv("blade_root_fillet_m", max(0.001, 0.011 * mean))
        setv("blade_te_thickness_m", max(0.0005, 0.005 * mean))

        # Reference annulus at 19 m/s, liner occupying ~63% of reference area.
        q3 = c["mdot_comb_air"] * R_AIR * c["Tt3_K"] / c["Pt3_Pa"]
        case = setv("D_case_in_m", max(sqrt(tunnel**2 + 4*q3/(pi*19.)), 1.28*d2))
        setv("OD_max_m", max(case + max(0.004, 0.04*case), 1.36*d2 + 0.003))
        inner = setv("D_liner_in_m", tunnel + max(0.005, 0.07*d2))
        outer = setv("D_liner_out_m", sqrt(inner**2 + 0.63*(case**2-tunnel**2))
                     if case > tunnel else inner + 0.01)
        area = max(1e-6, pi * (outer**2 - inner**2) / 4)
        qhot = c["mdot_t"] * R_AIR * (c["Tt3_K"] + c["Tt4_K"]) / (c["Pt3_Pa"] + c["Pt4_Pa"])
        residence = 0.002 if target < 200 else 0.0027
        length = max(1.25 * (outer-inner), residence * qhot / area)
        total = sum(setv(k, f * length) for k, f in zip(("L_pz_m","L_sz_m","L_dz_m"), (0.3,0.2,0.5)))
        setv("L_liner_total_m", total)
        setv("shaft_bearing_span_m", (0.62 * total if solid else total) + 0.63 * d2)
        count = setv("n_injectors", max(7, round(pi*(outer+inner)/0.066),
                     round(pi*(outer+inner)/(1.6*max(0.002, outer-inner)))))
        vap_flow = q3 * v["air_split_snout_swirler_pct"] / 100
        setv("vaporizer_tube_id_m", sqrt(4 * vap_flow / (pi * count * 88.)))

        # Cold gaps include thermal growth plus runout allowance.
        tir = setv("gdt_shaft_journal_tir_m", min(1e-5, 0.0005 * bore))
        setv("imp_tip_runout_max_m", tir)
        setv("gdt_bearing_bore_coaxiality_m", 1.5 * tir)
        setv("gdt_impeller_shroud_profile_tol_m", 3 * tir)
        setv("gdt_pilot_spigot_coaxiality_m", 1.8 * tir)
        setv("gdt_c5_tiebolt_preload_cold_N", 110e6 * bore**2)
        gap = setv("tip_clearance_hot_m", max(0.00015, 0.0018*d2))
        hot = setv("turb_tip_clearance_hot_m", max(0.00018, 0.0023*mean))
        growth = 0.5*d2*9e-6*(c["Tt3_K"]-c["Tt2_K"])
        setv("comp_tip_cl_cold_exit_m", gap + growth + tir)
        setv("comp_tip_cl_cold_inducer_m", gap + growth*tip/d2 + tir)
        setv("turb_tip_cl_cold_radial_m", hot + 0.5*mean*13e-6*(c["Tt4_K"]-c["Tt5_K"]) + tir)
        cutoff = v["start_starter_cutoff_N_pct"] / 100
        inertia = 0.5 * (0.5*d2)**2 * (4400 * pi * d2**3 * 0.04)
        peak = setv("starter_bldc_peak_power_W", inertia*(cutoff*omega)**2 /
                    v["t_ground_start_target_max_s"] + 0.2 * cutoff**3 * c["W_c_W"])
        setv("starter_max_torque_Nm", 2*peak / (cutoff*omega))
        setv("pmg_regen_brake_power_W", 0.015*c["W_t_W"])
        setv("egt_transient_limit_C", c["Tt5_K"] - 273.15 + 110.)
        catalog_values, _, _ = self.catalog_repository.resolve(v,policy.protected_keys)
        changes.update(catalog_values)
        return changes
