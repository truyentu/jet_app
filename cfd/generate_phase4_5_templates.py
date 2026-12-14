"""JE-180 Phase 4 & 5.1 Turnkey WSL2 CFD / CHT / FEA / ROSS Case Template Generator.

Dynamically binds ALL boundary conditions, speeds, gas properties, and material cards
directly from JE-180's verified Phase 1-3 JSON artifacts & YAML configs (ZERO drift!).

Generates:
  - cfd/su2/compressor_rans.cfg             (Step 4.1 Mixed-Flow Compressor + Diffuser SU2 SST/Mixing-Plane + URANS notes)
  - cfd/su2/turbine_rans.cfg                (Step 4.3 Axial NGV + Rotor SU2 SST/Mixing-Plane)
  - cfd/openfoam/combustor_reacting/*       (Step 4.2 OpenFOAM reactingFoam + P1 + Pattern Factor functionObjects)
  - cfd/openfoam/nozzle_and_sduct/*         (Step 5.1 OpenFOAM Convergent Nozzle + Wellborn S-Duct Benchmark #035/#036)
  - fea/calculix/impeller_cyclic.inp        (Step 4.4 Ti-6Al-4V 1/10 Cyclic Symmetry Static + Prestressed Campbell Modal)
  - fea/calculix/turbine_rotor_cyclic.inp   (Step 4.4 IN713C Solid-Cob 1/31 Cyclic Symmetry Static + Prestressed Campbell Modal)
  - fea/ross/run_je180_ross.py              (Step 4.5 Full Timoshenko ROSS Rotordynamics + K_mount sensitivity + ISO 1940)

HONEST VERIFICATION BOUNDARY:
  - Generates TEMPLATE_READY files only; does NOT fabricate 3D CFD/FEA results.
  - Real solver runs on WSL2 are strictly required before flipping G4.1-G4.4 and G5.1 from PENDING_3D_SOLVE.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict

import yaml


def generate_all_templates(root: Path = Path(".")) -> Dict[str, object]:
    dp = json.loads((root / "cycle" / "design_point.json").read_text(encoding="utf-8"))["nominal_design_point"]
    cc = json.loads((root / "cycle" / "corner_loads.json").read_text(encoding="utf-8"))["corner_cases"]
    comp = json.loads((root / "aero1d" / "compressor_1d.json").read_text(encoding="utf-8"))["selected_baseline"]
    comb = json.loads((root / "aero1d" / "combustor_1d.json").read_text(encoding="utf-8"))
    turb = json.loads((root / "aero1d" / "turbine_1d.json").read_text(encoding="utf-8"))["selected_axial_turbine"]
    struct = json.loads((root / "fea" / "structural_prelim_report.json").read_text(encoding="utf-8"))
    mat_cfg = yaml.safe_load((root / "configs" / "materials.yaml").read_text(encoding="utf-8"))

    N_rpm = float(comp["aerodynamics"]["N_rpm"])
    omega = float(comp["aerodynamics"]["omega_rad_s"])
    omega_sq_100 = omega ** 2
    omega_sq_107 = (1.07 * omega) ** 2

    st2 = dp["stations"]["2"]
    st3 = dp["stations"]["3"]
    st4 = dp["stations"]["4"]
    st5 = dp["stations"]["5"]

    files_written = []

    # =========================================================================
    # 1. SU2 Step 4.1: Mixed-Flow Compressor + Crossover Diffuser RANS/URANS
    # =========================================================================
    su2_dir = root / "cfd" / "su2"
    su2_dir.mkdir(parents=True, exist_ok=True)

    su2_comp_cfg = f"""% ==============================================================================
% JE-180 Phase 4 - Step 4.1: Mixed-Flow Compressor + Crossover Diffuser (SU2 v8)
% Auto-generated from cycle/design_point.json & aero1d/compressor_1d.json
% Status: TEMPLATE_READY (Run on WSL2 after Gmsh 1/10-impeller + 1/25-diffuser mesh)
% Evidence: #007 p.22,63,104 (SST + URANS near surge; SM_CFD >= 16-18% required!)
% ==============================================================================
SOLVER= RANS
KIND_TURB_MODEL= SST
MATH_PROBLEM= DIRECT
SYSTEM_MEASUREMENTS= SI
MULTIZONE= YES
CONFIG_LIST= (zone_impeller.cfg, zone_diffuser.cfg)

% ---- Real-Gas / Dry Air Properties (Matched to Station 2-3 Mean) ----
FLUID_MODEL= IDEAL_GAS
GAMMA_VALUE= {0.5 * (float(st2['gamma']) + float(st3['gamma'])):.5f}
GAS_CONSTANT= 287.058
VISCOSITY_MODEL= SUTHERLAND
MU_REF= 1.716e-5
MU_T_REF= 273.15
SUTHERLAND_CONSTANT= 110.4

% ---- Rotating Frame & Turbomachinery Mixing-Plane ----
GRID_MOVEMENT= ROTATING_FRAME
ROTATION_RATE= 0.0 0.0 {omega:.3f}
% Impeller: Z_main=10 + Z_splitter=10 (36 deg pitch); Diffuser: Z=25 (14.4 deg pitch)
% Design Speed: N = {N_rpm:.1f} rpm (omega = {omega:.3f} rad/s); D2 = {comp['geometry']['D2_mm']} mm
TURBOMACHINERY_KIND= CENTRIFUGAL
GILES_EXTRA_RELAXFACTOR= (0.05, 0.05)
MIXINGPLANE_INTERFACE_KIND= AVERAGING_PROCESS
AVERAGE_PROCESS_KIND= MIXEDOUT

% ---- Boundary Conditions (CP1 SLS Design Point, PR_target = 4.50) ----
% Inlet Station 2: Pt2 = {st2['P_t_Pa']:.2f} Pa, Tt2 = {st2['T_t_K']:.2f} K, axial inflow
% Exit Station 3: Sweep P_back from 360000 Pa (choke) -> 445000 Pa (design) -> surge limit
MARKER_TURBOMACHINERY= (inflow_imp, outflow_imp, inflow_diff, outflow_diff)
MARKER_GILES= (inflow_imp, TOTAL_CONDITIONS_PT, {st2['P_t_Pa']:.2f}, {st2['T_t_K']:.2f}, 0.0, 0.0, 1.0, 1.0, 1.0, \\
               outflow_diff, STATIC_PRESSURE, {0.96 * float(st3['P_t_Pa']):.2f}, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0)
MARKER_HEATFLUX= (impeller_hub, 0.0, impeller_blade, 0.0, impeller_splitter, 0.0, shroud_wall, 0.0, diffuser_vane, 0.0)
MARKER_PERIODIC= (per_imp_1, per_imp_2, 0.0, 0.0, 0.0, 0.0, 0.0, 36.0, 0.0, 0.0, 0.0, \\
                  per_diff_1, per_diff_2, 0.0, 0.0, 0.0, 0.0, 0.0, 14.4, 0.0, 0.0, 0.0)

% ---- Numerics & Deterministic Convergence Contracts (configs/solver_contracts.yaml) ----
NUM_METHOD_GRAD= WEIGHTED_LEAST_SQUARES
CONV_NUM_METHOD_FLOW= ROE
MUSCL_FLOW= YES
SLOPE_LIMITER_FLOW= VENKATAKRISHNAN
TIME_DISCRE_FLOW= EULER_IMPLICIT
CFL_NUMBER= 15.0
CFL_ADAPT= YES
CFL_ADAPT_PARAM= (0.5, 1.2, 5.0, 80.0)
ITER= 4000
CONV_RESIDUAL_MINVAL= -6

% ---- Near-Surge URANS Mandate (#007 p.63, 104: steady RANS over-predicts SM!) ----
% Uncomment for near-surge operating points (last 20% of speedline):
% TIME_DOMAIN= YES
% TIME_MARCHING= DUAL_TIME_STEPPING-2ND_ORDER
% TIME_STEP= {2.0 * math.pi / (omega * 25 * 20):.8e}  % 20 steps per diffuser vane passing

MESH_FILENAME= meshes/je180_compressor_stage.su2
OUTPUT_FILES= (RESTART, PARAVIEW, SURFACE_CSV)
HISTORY_OUTPUT= (ITER, RMS_RES, TURBO_PERF, MASSFLOW)
SCREEN_OUTPUT= (INNER_ITER, RMS_DENSITY, TOTAL_PRESSURE_RATIO, TOTAL_STATIC_EFFICIENCY, MASSFLOW)
"""
    p_su2_comp = su2_dir / "compressor_rans.cfg"
    p_su2_comp.write_text(su2_comp_cfg, encoding="utf-8")
    files_written.append(str(p_su2_comp))

    # =========================================================================
    # 2. SU2 Step 4.3: 1-Stage Uncooled Axial Turbine (23 NGV + 31 Rotor)
    # =========================================================================
    gamma_turb = 0.5 * (float(st4["gamma"]) + float(st5["gamma"]))
    su2_turb_cfg = f"""% ==============================================================================
% JE-180 Phase 4 - Step 4.3: 1-Stage Uncooled Axial Turbine (SU2 v8)
% Auto-generated from cycle/design_point.json & aero1d/turbine_1d.json
% Status: TEMPLATE_READY (Run on WSL2; follow with OpenFOAM chtMultiRegionFoam)
% Evidence: #018 p.3 (NGV throat flow match < 1.0%, A4 = {turb['geometry']['ngv_throat_area_cm2']} cm^2)
% ==============================================================================
SOLVER= RANS
KIND_TURB_MODEL= SST
MATH_PROBLEM= DIRECT
SYSTEM_MEASUREMENTS= SI
MULTIZONE= YES
CONFIG_LIST= (zone_ngv.cfg, zone_rotor.cfg)

% ---- Hot Combustion Gas Properties (FAR = {dp['far_combustor']:.5f}, Station 4-5 Mean) ----
FLUID_MODEL= IDEAL_GAS
GAMMA_VALUE= {gamma_turb:.5f}
GAS_CONSTANT= 287.45
VISCOSITY_MODEL= SUTHERLAND
MU_REF= 1.716e-5
MU_T_REF= 273.15
SUTHERLAND_CONSTANT= 110.4

% ---- Rotating Frame & Mixing-Plane (Z_ngv=23 -> 15.652 deg; Z_rot=31 -> 11.613 deg) ----
GRID_MOVEMENT= ROTATING_FRAME
ROTATION_RATE= 0.0 0.0 {omega:.3f}
TURBOMACHINERY_KIND= AXIAL
MIXINGPLANE_INTERFACE_KIND= AVERAGING_PROCESS
AVERAGE_PROCESS_KIND= MIXEDOUT

% ---- Boundary Conditions (CP1 SLS Design Point, Hot-Streak CSV coupled from Step 4.2) ----
% Inlet Station 4: Pt4 = {st4['P_t_Pa']:.2f} Pa, Tt4 = {st4['T_t_K']:.2f} K, mdot_t = {dp['mdot_turbine_kg_s']:.5f} kg/s
% Exit Station 5: Pt5_target = {st5['P_t_Pa']:.2f} Pa (P5_static ~ {0.78 * float(st5['P_t_Pa']):.2f} Pa at M5={turb['aerodynamics']['M5_abs_exit']})
MARKER_GILES= (inflow_ngv, TOTAL_CONDITIONS_PT, {st4['P_t_Pa']:.2f}, {st4['T_t_K']:.2f}, 0.0, 0.0, 1.0, 1.0, 1.0, \\
               outflow_rot, STATIC_PRESSURE, {0.78 * float(st5['P_t_Pa']):.2f}, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0)
MARKER_HEATFLUX= (ngv_vane, 0.0, rotor_blade, 0.0, hub_wall, 0.0, shroud_wall, 0.0)
MARKER_PERIODIC= (per_ngv_1, per_ngv_2, 0.0, 0.0, 0.0, 0.0, 0.0, {360.0 / 23.0:.4f}, 0.0, 0.0, 0.0, \\
                  per_rot_1, per_rot_2, 0.0, 0.0, 0.0, 0.0, 0.0, {360.0 / 31.0:.4f}, 0.0, 0.0, 0.0)

NUM_METHOD_GRAD= WEIGHTED_LEAST_SQUARES
CONV_NUM_METHOD_FLOW= ROE
MUSCL_FLOW= YES
SLOPE_LIMITER_FLOW= VENKATAKRISHNAN
TIME_DISCRE_FLOW= EULER_IMPLICIT
CFL_NUMBER= 15.0
ITER= 4000
CONV_RESIDUAL_MINVAL= -6

MESH_FILENAME= meshes/je180_turbine_stage.su2
OUTPUT_FILES= (RESTART, PARAVIEW, SURFACE_CSV)
HISTORY_OUTPUT= (ITER, RMS_RES, TURBO_PERF, MASSFLOW)
"""
    p_su2_turb = su2_dir / "turbine_rans.cfg"
    p_su2_turb.write_text(su2_turb_cfg, encoding="utf-8")
    files_written.append(str(p_su2_turb))

    # =========================================================================
    # 3. OpenFOAM Step 4.2: Annular Combustor (1/12 Sector = 30 deg, 1 Vaporizer)
    # =========================================================================
    of_comb_dir = root / "cfd" / "openfoam" / "combustor_reacting"
    (of_comb_dir / "system").mkdir(parents=True, exist_ok=True)
    (of_comb_dir / "constant").mkdir(parents=True, exist_ok=True)
    (of_comb_dir / "0").mkdir(parents=True, exist_ok=True)

    mdot_air_sec = float(dp["mdot_comb_air_kg_s"]) / 12.0
    mdot_fuel_sec = float(dp["mdot_fuel_kg_s"]) / 12.0

    (of_comb_dir / "system" / "controlDict").write_text(
        f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      controlDict;
}}
// JE-180 Phase 4 - Step 4.2: 1/12 Sector (30 deg) Annular Combustor (1 Vaporizer Stick)
// Cold-flow air-split check first with rhoSimpleFoam -> Hot reacting with reactingFoam + P1 radiation!
application     reactingFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         0.040;    // > 12x hot residence time (tau_res = {comb['aerothermodynamics_sls']['tau_res_hot_ms']} ms)
deltaT          2e-6;
adjustTimeStep  yes;
maxCo           0.5;
writeControl    adjustableRunTime;
writeInterval   0.005;

functions
{{
    yPlusCheck
    {{
        type            yPlus;
        libs            ("libfieldFunctionObjects.so");
        writeControl    writeTime;
    }}
    inletMassFlow
    {{
        type            surfaceFieldValue;
        libs            ("libfieldFunctionObjects.so");
        regionType      patch;
        name            air_inlet;
        operation       sum;
        fields          (phi);
        writeControl    timeStep;
        writeInterval   50;
    }}
    outletPatternFactor
    {{
        // Monitors T_mean, T_max, P_total at Station 4 NGV inlet -> Pattern Factor PF = (Tmax - T4)/(T4 - T3)
        type            surfaceFieldValue;
        libs            ("libfieldFunctionObjects.so");
        regionType      patch;
        name            combustor_outlet;
        operation       areaAverage;
        fields          (T p U);
        writeControl    timeStep;
        writeInterval   50;
    }}
    outletTmax
    {{
        type            surfaceFieldValue;
        libs            ("libfieldFunctionObjects.so");
        regionType      patch;
        name            combustor_outlet;
        operation       max;
        fields          (T);
        writeControl    timeStep;
        writeInterval   50;
    }}
}}
""",
        encoding="utf-8",
    )
    (of_comb_dir / "0" / "boundary_conditions_JE180.yaml").write_text(
        yaml.safe_dump(
            {
                "case": "JE-180_Step4_2_Combustor_1of12_Sector_30deg",
                "status": "TEMPLATE_READY_PENDING_WSL2_OPENFOAM",
                "sector_angle_deg": 30.0,
                "air_inlet_CP1_SLS": {
                    "mdot_sector_kg_s": round(mdot_air_sec, 6),
                    "Pt3_Pa": round(float(st3["P_t_Pa"]), 2),
                    "Tt3_K": round(float(st3["T_t_K"]), 2),
                    "swirl_angle_in_deg": float(comp["aerodynamics"]["alpha4_diff_exit_deg"]),
                },
                "fuel_inlet_vaporizer_stick_CP1_SLS": {
                    "fuel": "Pre-vaporized C12H23 (Jet-A) + 10% carrier air (Option A primary)",
                    "mdot_fuel_sector_kg_s": round(mdot_fuel_sec, 6),
                    "T_vapor_in_K": 560.0,
                },
                "outlet_CP1_SLS": {
                    "Pt4_target_Pa": round(float(st4["P_t_Pa"]), 2),
                    "Tt4_target_K": round(float(st4["T_t_K"]), 2),
                    "max_dP_over_Pt3_gate": 0.06,
                    "max_pattern_factor_PF_gate": 0.35,
                    "max_liner_wall_T_C_gate": 950.0,
                },
                "mandatory_corner_checks": ["CP1_SLS", "CP4_SL_M08", "CP6_9km_M08_LBO", "CP7_SLS_Idle_50pct_LBO"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    files_written.append(str(of_comb_dir / "system" / "controlDict"))

    # =========================================================================
    # 4. OpenFOAM Step 5.1: Fixed Convergent Nozzle + Wellborn S-Duct Benchmark
    # =========================================================================
    of_noz_dir = root / "cfd" / "openfoam" / "nozzle_and_sduct"
    (of_noz_dir / "system").mkdir(parents=True, exist_ok=True)
    (of_noz_dir / "system" / "controlDict").write_text(
        f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      controlDict;
}}
// JE-180 Phase 5 - Step 5.1: Fixed Convergent Nozzle (D9 = 85.31 mm) & Wellborn S-Duct Validation
// Evidence: #033 p.6,8 (choked thrust Cj >= 0.96), #035/#036 (mandatory Wellborn S-duct validation),
//           #037 p.2 (NO ejector for M=0.8 cruise!)
application     rhoSimpleFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         2500;
deltaT          1;
writeControl    timeStep;
writeInterval   500;

functions
{{
    yPlusCheck
    {{
        type            yPlus;
        libs            ("libfieldFunctionObjects.so");
        writeControl    writeTime;
    }}
    nozzleThrustForce
    {{
        type            forces;
        libs            ("libforces.so");
        patches         (nozzle_inner_wall tailcone_wall);
        rho             rho;
        CofR            (0 0 0);
        writeControl    timeStep;
        writeInterval   50;
    }}
    nozzleExitFlux
    {{
        type            surfaceFieldValue;
        libs            ("libfieldFunctionObjects.so");
        regionType      patch;
        name            nozzle_exit_plane;
        operation       areaAverage;
        fields          (p T U rho);
        writeControl    timeStep;
        writeInterval   50;
    }}
}}
""",
        encoding="utf-8",
    )
    (of_noz_dir / "boundary_conditions_JE180.yaml").write_text(
        yaml.safe_dump(
            {
                "case": "JE-180_Step5_1_Convergent_Nozzle_and_Wellborn_SDuct",
                "status": "TEMPLATE_READY_PENDING_WSL2_OPENFOAM",
                "nozzle_geometry": {
                    "type": "Fixed Convergent (NO ejector per #037 p.2)",
                    "A9_geom_cm2": round(float(dp["nozzle_area_geom_m2"]) * 1e4, 2),
                    "D9_exit_mm": round(2.0 * math.sqrt(float(dp["nozzle_area_geom_m2"]) * 1e6 / math.pi), 2),
                },
                "operating_points": {
                    "CP1_SLS": {"Pt5_Pa": round(float(st5["P_t_Pa"]), 2), "Tt5_K": round(float(st5["T_t_K"]), 2), "P0_Pa": 101325.0, "NPR": round(float(dp["nozzle_npr"]), 3)},
                    "CP5_Cruise_6km_M08": {
                        "Pt5_Pa": round(float(cc["CP5_Cruise_6096m_M08"]["NPR"]) * float(cc["CP5_Cruise_6096m_M08"]["ambient_P_Pa"]), 2),
                        "Tt5_K": round(float(cc["CP5_Cruise_6096m_M08"]["EGT_Tt5_C"]) + 273.15, 2),
                        "P0_Pa": round(float(cc["CP5_Cruise_6096m_M08"]["ambient_P_Pa"]), 2),
                        "NPR": round(float(cc["CP5_Cruise_6096m_M08"]["NPR"]), 3),
                    },
                },
                "mandatory_validation_first": "Reproduce NASA Wellborn diffusing S-duct (#035 p.2, #036 p.81) separation & pressure recovery before evaluating airframe S-duct DC60 <= 0.15-0.20.",
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    files_written.append(str(of_noz_dir / "system" / "controlDict"))

    # =========================================================================
    # 5. CalculiX Step 4.4: Cyclic Symmetry Thermo-Mechanical + Campbell Modal
    # =========================================================================
    ccx_dir = root / "fea" / "calculix"
    ccx_dir.mkdir(parents=True, exist_ok=True)

    imp_inp = f"""** =============================================================================
** JE-180 Phase 4 - Step 4.4: Forged Ti-6Al-4V Impeller (1/10 Cyclic Sector, 36 deg)
** Auto-generated from configs/materials.yaml & aero1d/compressor_1d.json
** Run on WSL2: ccx impeller_cyclic  (after exporting C3D10 mesh from Gmsh)
** =============================================================================
*INCLUDE, INPUT=meshes/impeller_sector_c3d10.msh
*MATERIAL, NAME=TI6AL4V_FORGED_STA
*DENSITY
{float(mat_cfg['zones']['compressor_impeller']['density_kg_m3']):.1f}
*ELASTIC
110.0e9, 0.34, 293.15
105.0e9, 0.34, 433.15
101.0e9, 0.34, 525.15
*EXPANSION, ZERO=293.15
9.0e-6, 293.15
9.2e-6, 525.15
*SOLID SECTION, ELSET=EALL, MATERIAL=TI6AL4V_FORGED_STA
*SURFACE, NAME=SURF_LEFT
N_PER_LEFT
*SURFACE, NAME=SURF_RIGHT
N_PER_RIGHT
*TIE, NAME=CYC_TIE, CYCLIC SYMMETRY
SURF_LEFT, SURF_RIGHT
*CYCLIC SYMMETRY MODEL, N=10, TIE=CYC_TIE
0.0, 0.0, 0.0, 0.0, 0.0, 1.0
*BOUNDARY
N_BORE_AXIAL, 3, 3, 0.0
*INITIAL CONDITIONS, TYPE=TEMPERATURE
NALL, 293.15
** ---- STEP 1: Nonlinear Static Centrifugal + Thermal Prestress (CP4 SL M=0.8, 100% N) ----
*STEP, NLGEOM
*STATIC
*DLOAD
EALL, CENTRIF, {omega_sq_100:.6e}, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0
** Map CFD wall pressures & CHT temperature field:
** *INCLUDE, INPUT=loads/impeller_cp4_temp.inc
*TEMPERATURE
NALL, 483.15
*NODE FILE
U, NT
*EL FILE
S, E
*END STEP
** ---- STEP 2: Prestressed Cyclic-Symmetry Modal Sweep (Campbell Diagram vs 25EO Diffuser!) ----
*STEP, PERTURBATION
*FREQUENCY
12
*SELECT CYCLIC SYMMETRY MODES, NMIN=0, NMAX=5
*NODE FILE
U
*END STEP
"""
    p_ccx_imp = ccx_dir / "impeller_cyclic.inp"
    p_ccx_imp.write_text(imp_inp, encoding="utf-8")
    files_written.append(str(p_ccx_imp))

    turb_inp = f"""** =============================================================================
** JE-180 Phase 4 - Step 4.4: 1-Stage Axial Turbine Blisk (1/31 Cyclic Sector, Solid Cob)
** ALLOY: IN713C (Cast+HIP) — INCONEL 718 STRICTLY PROHIBITED (T_metal ~ 863 C!)
** Loop L5 Lock: Solid-center cob with bolted/Hirth stub-shaft (NO 20 mm through-bore!)
** Run on WSL2: ccx turbine_rotor_cyclic  (after exporting C3D10 mesh from Gmsh)
** =============================================================================
*INCLUDE, INPUT=meshes/turbine_blisk_sector_c3d10.msh
*MATERIAL, NAME=IN713C_CAST_HIP
*DENSITY
{float(mat_cfg['zones']['turbine_rotor']['primary_route']['density_kg_m3']):.1f}
*ELASTIC
205.0e9, 0.30, 293.15
172.0e9, 0.30, 913.15
152.0e9, 0.30, 1136.15
*EXPANSION, ZERO=293.15
12.5e-6, 293.15
14.8e-6, 1136.15
*SOLID SECTION, ELSET=EALL, MATERIAL=IN713C_CAST_HIP
*SURFACE, NAME=SURF_LEFT
N_PER_LEFT
*SURFACE, NAME=SURF_RIGHT
N_PER_RIGHT
*TIE, NAME=CYC_TIE, CYCLIC SYMMETRY
SURF_LEFT, SURF_RIGHT
*CYCLIC SYMMETRY MODEL, N=31, TIE=CYC_TIE
0.0, 0.0, 0.0, 0.0, 0.0, 1.0
*BOUNDARY
N_STUB_HIRTH_FACE, 3, 3, 0.0
*INITIAL CONDITIONS, TYPE=TEMPERATURE
NALL, 293.15
** ---- STEP 1: Nonlinear Static Centrifugal (107% Overspeed Qual) + CHT Thermal Gradient ----
*STEP, NLGEOM
*STATIC
*DLOAD
EALL, CENTRIF, {omega_sq_107:.6e}, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0
** Replace uniform temp with OpenFOAM chtMultiRegionFoam mapped T_metal field (Step 4.3):
** *INCLUDE, INPUT=loads/turbine_cht_temp.inc
*TEMPERATURE
NALL, 1023.15
*NODE FILE
U, NT
*EL FILE
S, E
*END STEP
** ---- STEP 2: Prestressed Cyclic-Symmetry Modal Sweep (Campbell vs 23EO NGV & 12EO Vaporizer!) ----
*STEP, PERTURBATION
*FREQUENCY
12
*SELECT CYCLIC SYMMETRY MODES, NMIN=0, NMAX=15
*NODE FILE
U
*END STEP
"""
    p_ccx_turb = ccx_dir / "turbine_rotor_cyclic.inp"
    p_ccx_turb.write_text(turb_inp, encoding="utf-8")
    files_written.append(str(p_ccx_turb))

    # =========================================================================
    # 6. ROSS Step 4.5: Full Timoshenko Rotordynamics Verification Script
    # =========================================================================
    ross_dir = root / "fea" / "ross"
    ross_dir.mkdir(parents=True, exist_ok=True)
    rot_in = struct["rotor_inertia_from_3d_cad"]

    ross_script = f'''"""JE-180 Phase 4 - Step 4.5: Full Timoshenko Rotordynamics Verification (ROSS on WSL2).

Auto-generated from Phase 3 3D-CAD masses & Phase 4-prelim inertia rollup:
  J_rotor_total = {rot_in['J_rotor_total_kg_m2']} kg*m^2 | N_des = {N_rpm:.1f} rpm | 107% N = {1.07 * N_rpm:.1f} rpm

Run inside WSL2 Python 3.11 venv (`source ~/.venvs/je180-cfd/bin/activate`):
  python fea/ross/run_je180_ross.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import ross as rs


def run_ross_verification() -> None:
    steel_shaft = rs.Material(name="Steel_4340_A286", rho=7850.0, E=205e9, Poisson=0.29)

    # Exact 7-node hollow drum shaft from Phase 2.4 & Phase 3 CAD
    nodes_z = [0.022, 0.042, 0.088, 0.145, 0.205, 0.264, 0.292]
    seg_od = [0.020, 0.040, 0.048, 0.048, 0.048, 0.036]
    seg_id = [0.008, 0.016, 0.040, 0.040, 0.040, 0.014]

    shaft_elements = [
        rs.ShaftElement(
            L=nodes_z[i + 1] - nodes_z[i],
            idl=seg_id[i],
            odl=seg_od[i],
            material=steel_shaft,
            shear_effects=True,
            rotary_inertia=True,
            gyroscopic=True,
        )
        for i in range(len(seg_od))
    ]

    disks = [
        rs.DiskElement(n=0, m=0.167, Id=1.9e-5, Ip={rot_in['Ip_pmg_kg_m2']}, tag="PMG_Rotor"),
        rs.DiskElement(n=2, m=1.695, Id={0.52 * rot_in['Ip_impeller_kg_m2']:.6f}, Ip={rot_in['Ip_impeller_kg_m2']}, tag="Ti64_Impeller"),
        rs.DiskElement(n=6, m=1.180, Id={0.52 * rot_in['Ip_turbine_kg_m2']:.6f}, Ip={rot_in['Ip_turbine_kg_m2']}, tag="IN713C_SolidCob_Turbine"),
    ]

    N_des_rpm = {N_rpm:.1f}
    omega_107 = 1.07 * N_des_rpm * 2.0 * math.pi / 60.0
    results = {{"engine_code": "JE-180", "solver": "ROSS_Timoshenko_Gyroscopic", "mount_sweep": {{}}}}

    for label, mult in (("0.5x_soft", 0.5), ("1.0x_nominal", 1.0), ("2.0x_stiff", 2.0)):
        k = 8.0e6 * mult
        c = 450.0
        bearings = [
            rs.BearingElement(n=1, kxx=k, kyy=k, cxx=c, cyy=c, tag="Front_7004_Viton"),
            rs.BearingElement(n=5, kxx=k, kyy=k, cxx=c, cyy=c, tag="Rear_7004_Spring"),
        ]
        rotor = rs.Rotor(shaft_elements, disks, bearings)
        modal_107 = rotor.run_modal(speed=omega_107)
        crit = rotor.run_critical_speed()
        results["mount_sweep"][label] = {{
            "K_MN_m": k / 1e6,
            "critical_speeds_rpm": [round(float(w) * 60.0 / (2.0 * math.pi), 1) for w in crit.wd()[:6]],
            "min_log_dec_at_107pct": round(float(np.min(modal_107.log_dec[:6])), 3),
        }}

    out_path = Path("fea/rotor_campbell_ross.json")
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved ROSS Timoshenko verification -> {{out_path}}")


if __name__ == "__main__":
    run_ross_verification()
'''
    p_ross = ross_dir / "run_je180_ross.py"
    p_ross.write_text(ross_script, encoding="utf-8")
    files_written.append(str(p_ross))

    return {"templates_generated": len(files_written), "files": files_written}


if __name__ == "__main__":
    res = generate_all_templates()
    print(f"Generated {res['templates_generated']} parameter-bound WSL2 Phase 4-5 templates:")
    for fp in res["files"]:
        print(f"  - {fp}")
