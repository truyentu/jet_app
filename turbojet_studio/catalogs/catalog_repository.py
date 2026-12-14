"""Immutable catalog snapshot shared by sizing, MDA and the input contract."""
from dataclasses import dataclass, asdict
from hashlib import sha256
from functools import cached_property
from math import pi
import json
from .bearings import BEARINGS, select_bearing
from .seals import SEALS
from .starter_generator import STARTERS, select_starter_generator
from .fuel_system import FUEL_SYSTEM, select_fuel_system
from .materials import MATERIALS

NO_FEASIBLE_COMPONENT = "NO_FEASIBLE_COMPONENT"


@dataclass(frozen=True)
class CatalogRepository:
    version: str = "4.0"
    bearings: tuple = BEARINGS
    seals: tuple = SEALS
    fuel_system: tuple = FUEL_SYSTEM
    starters: tuple = STARTERS
    materials: tuple = MATERIALS

    @cached_property
    def catalog_sha256(self):
        return sha256(json.dumps(asdict(self),sort_keys=True,separators=(",",":"),
                                 allow_nan=False).encode()).hexdigest()

    def select_bearing(self,*args,**kwargs):
        return select_bearing(*args, bearings=self.bearings, **kwargs)

    def bearing_for(self,v,protected,*,min_bore=None,max_od=None,loads=None):
        rpm = v["N_des_rpm"]
        if min_bore is None:
            torque = v["W_t_W"]*30/(pi*rpm)
            factor = .68 if v["shaft_architecture"]=="solid_shaft_small_micro" else .46
            min_bore = max((16*torque/(pi*45e6))**(1/3),factor*v["D1h_imp_m"])
        if max_od is None:
            max_od = v["D_shaft_tunnel_m"]-.002
        axial,radial = loads or (.5*v["F_sls_target_N"],.15*v["F_sls_target_N"])
        foil = v["bearing_arch_type"]=="gas_foil_oil_free_low_alt"
        kind = {"gas_foil_oil_free_low_alt":"foil","hybrid_ceramic_angular_contact_2brg":"Si3N4"}.get(
            v["bearing_arch_type"],"unsupported")
        return self.select_bearing(min_bore,max_od,rpm*v["N_overspeed_qual_pct"]/100,axial,radial,
                                   0 if foil else v["turb_mission_life_target_h"],kind=kind,
                                   locked={k:v[k] for k in protected if k.startswith("bearing_")})

    def resolve(self,v,protected,*,loads=None):
        choice = self.bearing_for(v,protected,loads=loads)
        b = choice.component
        demand = v["far_combustor"]*v["mdot_air_kg_s"]*(1+v["bearing_lube_fuel_frac"])
        pump,valve = select_fuel_system(1.15*demand,v["Pt3_Pa"]-v["P0_Pa"]+6e5,self.fuel_system)
        motor = select_starter_generator(v["starter_bldc_peak_power_W"],v["starter_max_torque_Nm"],
                                         v["N_des_rpm"]*v["N_overspeed_qual_pct"]/100,
                                         v["P_elec_W"],self.starters)
        radius = max(v["comp_balance_seal_radius_m"],v["turb_rim_seal_radius_m"])
        seal = min((s for s in self.seals if s.max_radius_m>=radius),key=lambda s:s.max_radius_m,default=None)
        items = dict(bearing=b,pump=pump,valve=valve,starter=motor,seal=seal)
        changes = {}
        if b:
            changes.update(bearing_bore_d_m=b.bore_d_m,bearing_outer_D_m=b.outer_D_m)
            if b.C_dyn_N is not None:
                changes.update(bearing_dynamic_C_N=b.C_dyn_N,bearing_preload_wave_spring_N=b.preload_range_N[0])
        if pump:
            changes["fuel_pump_max_dp_Pa"] = pump.dp_max
        if motor:
            changes.update(starter_bldc_peak_power_W=motor.peak_power_W,starter_max_torque_Nm=motor.max_torque_Nm)
        missing = [k for k,c in items.items() if c is None]
        if v["turbine_rotor_material"].startswith("IN718") and v["turbine_cooling_mode"]=="uncooled":
            raise ValueError("IN718 prohibited for uncooled turbine rotor")
        summary = dict(version=self.version,status=NO_FEASIBLE_COMPONENT if missing else "SELECTED",
                       components={k:c.code for k,c in items.items() if c},missing=missing,
                       rejection_reasons=choice.rejection_reasons if not b else {},
                       fidelity="preliminary",creep_data_verified=False)
        return {k:x for k,x in changes.items() if k not in protected},summary,seal


DEFAULT_CATALOG = CatalogRepository()
