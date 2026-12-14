"""Coaxial BLDC/PMG sizing envelopes. Reference classes pending vendor data."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StarterGenerator:
    code: str
    peak_power_W: float
    max_torque_Nm: float
    N_max_rpm: float
    P_elec_W: float


STARTERS = (StarterGenerator("PMG-REF-05",500,.2,240000,250),
            StarterGenerator("PMG-REF-3",3000,2,160000,1200),
            StarterGenerator("PMG-REF-10",10000,9,100000,2500),
            StarterGenerator("PMG-REF-15",15000,25,80000,5000))


def select_starter_generator(peak_power_W,max_torque_Nm,N_max_rpm,P_elec_W,components=STARTERS):
    return min((c for c in components if c.peak_power_W>=peak_power_W and
                c.max_torque_Nm>=max_torque_Nm and c.N_max_rpm>=N_max_rpm and c.P_elec_W>=P_elec_W),
               key=lambda c:c.peak_power_W,default=None)
