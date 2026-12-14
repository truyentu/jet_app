"""Preliminary 1D-to-geometry bridge. No mesh retained on DesignState."""
from .meridional_geometry import meridional_geometry
from .spanwise_distribution import spanwise_distribution
from .blade_sections import blade_sections
from .throughflow_result import ThroughflowResult


def solve_engine_throughflow(state, graph, *, n_span=7, vortex="free", blockage=.97, max_iter=45):
    try:
        geom = meridional_geometry(state)
        rows = spanwise_distribution(state, geom, n_span=n_span, vortex=vortex,
                                     blockage=blockage, max_iter=max_iter)
        mass = max(abs(d.residuals_kg_s[-1])/state["mdot_air_kg_s" if i<4 else "mdot_turb_kg_s"]
                   for i,d in enumerate(rows))*100
        energy = 100*max(abs((rows[j].power_W-rows[i].power_W)/state[k]-1)
                         for i,j,k in ((0,1,"W_c_W"),(7,6,"W_t_W")))
        reasons = []
        ok = all(d.converged for d in rows) and energy < .001
        if not ok:
            reasons.append("throughflow_not_converged")
        context = getattr(state, "auxiliary_context", {})
        if context.get("catalog_summary",{}).get("status")=="NO_FEASIBLE_COMPONENT":
            reasons.append("NO_FEASIBLE_COMPONENT")
        if not state["coupled_mda_converged"]:
            reasons.append("mda_not_converged")
        if any(d.points[0].C_m <= 0 for d in rows):
            reasons.append("hub_reverse_flow")
        blades = [blade_sections(rows[i],rows[i+1],i in (0,6),state["blade_te_thickness_m"])
                  for i in (0,2,4,6)]
        if not state["Z_diff_vanes"]:
            blades[1] = ()
        hub = min(blades[i][0].reaction for i in (0,3))
        if hub <= 0:
            reasons.append("nonpositive_hub_reaction")
        if any(s.reaction <= 0 for i in (0,3) for s in blades[i][1:]):
            reasons.append("nonpositive_span_reaction")
        return ThroughflowResult(ok,mass,energy,hub,not reasons,tuple(reasons),rows,*blades)
    except (ValueError, ArithmeticError, TypeError) as exc:
        return ThroughflowResult(False,None,None,None,False,(str(exc),))
