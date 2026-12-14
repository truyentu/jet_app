"""Process-specific screening records. Missing data never inherit another process."""
from dataclasses import dataclass
from enum import Enum
from math import isfinite

PENDING_VERIFICATION = "PENDING_VERIFICATION"


class Process(str, Enum):
    INVESTMENT_CAST_HIP = "INVESTMENT_CAST_HIP"
    FORGED_CNC = "FORGED_CNC"
    LPBF_HIP_XY = "LPBF_HIP_XY"
    LPBF_HIP_Z = "LPBF_HIP_Z"


@dataclass(frozen=True, slots=True)
class Material:
    alloy: str
    process: Process
    heat_treatment: str
    source: str
    uncertainty: str
    # T [K], E [GPa], alpha [micro/K], k [W/m/K], YS and UTS [MPa]
    points: tuple
    HCF: tuple = ()
    LCF: tuple = ()
    creep: tuple = ()
    creep_data_verified: bool = False

    @property
    def lpbf_spec(self):
        if self.process in (Process.LPBF_HIP_XY,Process.LPBF_HIP_Z):
            from ..solvers.dfam_gdt_mfg_1d import MELTPOOLNET_ALLOY_DB
            return MELTPOOLNET_ALLOY_DB.get(self.alloy)

    @property
    def valid_temperature_K(self):
        return self.points[0][0],self.points[-1][0]

    @property
    def uncooled_rotor_allowed(self):
        return self.alloy == "IN713C" and self.process == Process.INVESTMENT_CAST_HIP

    @property
    def fatigue_status(self):
        return "VERIFIED" if self.LCF and self.HCF and self.creep and self.creep_data_verified else PENDING_VERIFICATION

    def at(self,T_K):
        low,high = self.valid_temperature_K
        if not isfinite(T_K) or not low <= T_K <= high:
            raise ValueError("temperature outside material data domain")
        a = max(row for row in self.points if row[0]<=T_K)
        b = min(row for row in self.points if row[0]>=T_K)
        w = (T_K-a[0])/(b[0]-a[0]) if b!=a else 0.
        names = ("E_Pa","alpha_per_K","k_W_mK","sigma_y_Pa","UTS_Pa")
        return {k:None if x is None or y is None else (x+(y-x)*w)*scale
                for k,x,y,scale in zip(names,a[1:],b[1:],(1e9,1e-6,1,1e6,1e6))}


def _forged(F,E,alpha,k):
    # Special Metals 718 tables 4,5,22. Forged round tensile endpoints.
    w = (F-70)/1130
    return ((F-32)/1.8+273.15,E*6.894757,alpha*1.8 if alpha else None,k*.144228,
            (155-21*w)*6.894757,(187-31*w)*6.894757)


_LPBF = "Kasperovich et al. 2025 Supplement Table S1, HIP, room temperature"
MATERIALS = (
    Material("IN718",Process.FORGED_CNC,"1800 F anneal + duplex age",
             "Special Metals INCONEL 718 tables 4, 5, 22, 6-inch round",
             "Preliminary elastic and thermal bulk proxy, interpolated tensile strength, scatter unknown",
             tuple(_forged(*p) for p in ((70,29,None,79),(200,28.4,7.31,87),(400,27.6,7.53,100),
                                          (600,26.7,7.74,112),(800,25.8,7.97,124),
                                          (1000,24.8,8.09,136),(1200,23.7,8.39,148)))),
    Material("IN718",Process.LPBF_HIP_XY,"HIP",_LPBF,"E ±9 GPa, YS ±4 MPa, UTS ±3 MPa",
             ((293.15,203,None,None,798,1198),)),
    Material("IN718",Process.LPBF_HIP_Z,"HIP",_LPBF,"E ±7 GPa, YS ±4 MPa, UTS ±3 MPa",
             ((293.15,192,None,None,762,1142),)),
    Material("IN713C",Process.INVESTMENT_CAST_HIP,"HIP","turbine_hot_1d IN713C_cast_HIP disk reference",
             "Preliminary, scatter unknown",((950.,172,14.8,None,620,735),)),
)


def get_material(alloy,process,heat_treatment=None,materials=MATERIALS):
    matches = [m for m in materials if m.alloy==alloy and m.process==process
               and (heat_treatment is None or m.heat_treatment==heat_treatment)]
    if len(matches)!=1:
        raise KeyError((alloy,process,heat_treatment))
    return matches[0]
