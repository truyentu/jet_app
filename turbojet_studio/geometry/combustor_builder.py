from .mesh import revolve, tube


def combustor(s, layout, level):
    z, r = layout.z_mm, layout.r_mm
    n = 48*level
    wall = 1000*s["liner_wall_thickness_m"]
    zones = [z[k] for k in ("comb_start", "pz_end", "sz_end", "comb_end")]
    surfaces = {
        "casing": tube(zones[0], z["ngv_end"], r["case_in"], r["case"], n),
        "tunnel": tube(zones[0], zones[-1], r["tunnel"]-wall, r["tunnel"], n),
    }
    for key, sign in (("liner_out", -1), ("liner_in", 1)):
        surfaces[key] = revolve([(x, r[key]) for x in zones] +
                                [(x, r[key]+sign*wall) for x in reversed(zones)], n)
    kind, count = s["fuel_injection_type"], s["n_injectors"]
    mid = .5*(r["liner_in"]+r["liner_out"])
    a, b = zones[:2]
    if kind == "rotary_slinger":
        surfaces["slinger_disk"] = tube(a, a+wall, r["liner_in"]+2*wall, mid, n)
        radius = (s.get("slinger_orifice_dia_m") or .001)*500
        a, b = a+wall, a+3*wall
        mid -= 2*radius
    elif kind.startswith("vaporizer"):
        radius = 500*s["vaporizer_tube_id_m"]
        wall = 1000*s["vaporizer_wall_m"]
    else:
        radius = .075*(r["liner_out"]-r["liner_in"])
        b = a+.35*(b-a)
        if kind == "swirler_dual_orifice":
            surfaces["pilot"] = tube(a, b+wall, .25*radius, .6*radius,
                                      10*level, count=count, offset=mid)
    surfaces[kind] = tube(a, b, radius, radius+wall, 12*level, count=count, offset=mid)
    return surfaces
