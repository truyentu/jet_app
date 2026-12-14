from .mesh import revolve, tube


def shaft_group(s, layout, level):
    z, r = layout.z_mm, layout.r_mm
    n = 40*level
    journal = r["journal"]
    a, b = z["brg_front"], z["brg_rear"]
    w = .3*r["bearing"]
    start, end = a-w*1.1, z["turb_end"]
    if s["shaft_architecture"].startswith("solid"):
        shaft = tube(start, end, 0., r["shaft"], n)
    else:
        od = r["shaft"]
        wall = s["shaft_wall_thickness_m"]*1000
        profile = [(start, journal), (z["imp_end"]+w, journal),
                   (z["imp_end"]+2*w, od), (b-2*w, od), (b-w, journal), (end, journal)]
        shaft = revolve(profile + [(x, y-wall) for x, y in reversed(profile)], n)
    bearings = {name: tube(c-w, c+w, r["bore"], r["bearing"], n)
                for name, c in (("front", a), ("rear", b))}
    spinner = revolve([(0., 0.), (.6*start, .7*r["hub"]), (start, r["hub"]), (start, 0.)], n)
    return {"shaft": shaft}, {"spinner": spinner}, bearings
