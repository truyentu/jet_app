"""Checks on the final float32 STL coordinates, plus local loft and fit checks."""
from types import MappingProxyType
import numpy as np
from .geometry_model import GeometryPart, GeometryValidationReport


def edge_defects(tri):
    """Exact float32 vertex welding, then count boundaries and mispaired edges."""
    points = tri.reshape(-1, 3)
    # A scalar projection accelerates sorting. Resolve any collisions exactly.
    keys = (points[:, 0].astype(float)*1.4142135623730951 +
            points[:, 1].astype(float)*1.7320508075688772 + points[:, 2])
    _, first, ids = np.unique(keys, return_index=True, return_inverse=True)
    if not np.array_equal(points[first[ids]], points):
        _, ids = np.unique(points, axis=0, return_inverse=True)
    u = ids.ravel()
    v = np.roll(u.reshape(-1, 3), -1, axis=1).ravel()
    n = len(u)
    edges = np.minimum(u,v)*n + np.maximum(u,v)
    order = edges.argsort()
    pairs = edges[order]
    if n % 2 == 0 and np.array_equal(pairs[::2], pairs[1::2]) and (
            np.all(pairs[1:-1:2] != pairs[2::2]) and
            np.array_equal(u[order[::2]], v[order[1::2]])):
        # Paired edges alone miss two otherwise closed shells pinched at
        # a single vertex. Walk the outgoing half-edge cycles by doubling.
        mate = np.empty_like(order)
        mate[order] = order.reshape(-1, 2)[:, ::-1].ravel()
        step = mate + 1 - 3*(mate % 3 == 2)
        labels = np.arange(n)
        degree = np.bincount(u)
        for _ in range(int(degree.max()).bit_length()):
            labels = np.minimum(labels, labels[step])
            step = step[step]
        leaders = labels == np.arange(n)
        fans = np.bincount(u[leaders], minlength=len(degree))
        return 0, int(np.count_nonzero(fans != 1))
    _, start, counts = np.unique(pairs, return_index=True, return_counts=True)
    signs = np.add.reduceat(np.where(u < v, 1, -1)[order], start)
    return int((counts == 1).sum()), int(((counts > 2) | ((counts == 2) & (signs != 0))).sum())


def frozen(a):
    return np.frombuffer(a.tobytes(), dtype=a.dtype).reshape(a.shape)


def overhang_mask(tri, normals):
    z = tri[:, :, 2]
    return (normals[:, 2] < -np.cos(np.radians(44.5))) & (z.mean(axis=1) > z.min()+2)


def make_part(spec, shells):
    key, name, color = spec
    ranges, issues = {}, []
    pieces = []
    start = 0
    for label, shell in shells.items():
        pieces.append(shell.triangles)
        issues.extend(f"{key}.{label}: {err}" for err in shell.issues)
        ranges[label] = (start, start+len(shell.triangles))
        start += len(shell.triangles)
    tri = np.concatenate(pieces, dtype=np.float32)
    if not np.isfinite(tri).all():
        raise ValueError(f"Nonfinite geometry in {key}")
    a, b, c = tri.astype(float).transpose(1,0,2)
    cross = np.cross(b-a, c-a)
    mag = np.sqrt(np.einsum("ij,ij->i", cross, cross))
    degenerate = int((mag <= 1e-10).sum())
    normals = (cross / np.maximum(mag[:, None], 1e-12)).astype(np.float32)
    signed = np.einsum("ij,ij->i", a, cross)/6
    volume = 0.
    positive = True
    for i, j in ranges.values():
        vol = signed[i:j].sum()
        if vol < 0:
            tri[i:j] = tri[i:j, ::-1]
            normals[i:j] *= -1
            vol = -vol
        positive &= bool(vol > 0)
        volume += float(vol)
    boundary, bad = edge_defects(tri)
    mask = overhang_mask(tri, normals)
    pts = tri.reshape(-1, 3)
    bounds = tuple(tuple(float(op(x)) for x in pts.T) for op in (np.min, np.max))
    return GeometryPart(key, name, color, key.startswith("static_"),
                        key in ("crossover_diffuser_vanes", "turbine_ngv"),
                        frozen(tri), frozen(normals), float(100*mag[mask].sum()/max(mag.sum(), 1e-12)),
                        volume, float(mag.sum()/2), bounds, MappingProxyType(ranges),
                        positive and not (boundary or bad or degenerate),
                        boundary, degenerate, bad, tuple(issues))


def combine_parts(main, detail):
    from dataclasses import replace
    tri = frozen(np.concatenate((main.triangles_mm, detail.triangles_mm)))
    normals = frozen(np.concatenate((main.normals, detail.normals)))
    area = main.area_mm2 + detail.area_mm2
    offset = main.triangle_count
    names = dict(main.named_surfaces)
    names.update({k:(i+offset,j+offset) for k,(i,j) in detail.named_surfaces.items()})
    bounds = tuple(tuple(op(a,b) for a,b in zip(main.bounds_mm[i], detail.bounds_mm[i]))
                   for i, op in enumerate((min, max)))
    mask = overhang_mask(tri, normals)
    a, b, c = tri[mask].astype(float).transpose(1,0,2)
    pct = float(np.linalg.norm(np.cross(b-a,c-a), axis=1).sum()*50/area)
    return replace(main, triangles_mm=tri, normals=normals, area_mm2=area, bounds_mm=bounds,
                   volume_mm3=main.volume_mm3+detail.volume_mm3, overhang_lt45_pct=pct,
                   named_surfaces=MappingProxyType(names),
                   boundary_edges=main.boundary_edges+detail.boundary_edges,
                   nonmanifold_edges=main.nonmanifold_edges+detail.nonmanifold_edges,
                   degenerate_triangles=main.degenerate_triangles+detail.degenerate_triangles,
                   local_intersections=main.local_intersections+detail.local_intersections,
                   watertight_2manifold=main.watertight_2manifold and detail.watertight_2manifold)


def interference(s, layout):
    r, z = layout.r_mm, layout.z_mm
    warnings = []
    def fit(label, gap):
        if gap < -1.e-6:
            warnings.append(f"{label} interference {-gap:.3f} mm")
    wall = 1000*s["liner_wall_thickness_m"]
    fit("case / OD_max", r["case"]-r["case_in"])
    fit("impeller / case", min(r["case_in"], r["case"])-r["imp"]-500*s["b2_imp_m"]*
        np.cos(np.radians(s["cone_angle_deg"]))-1000*s["comp_tip_cl_cold_exit_m"])
    fit("diffuser / case", min(r["case"], r["case_in"])-r["diff"])
    fit("liner / case", min(r["case"], r["case_in"])-r["liner_out"])
    fit("liner / tunnel", r["liner_in"]-r["tunnel"])
    fit("liner walls", r["liner_out"]-r["liner_in"]-2*wall)
    fit("bearing bore / outer", r["bearing"]-r["bore"])
    fit("bearing journal / shaft", r["shaft"]-r["bore"])
    fit("shaft / bearing", r["bore"]-r["journal"])
    fit("bearing / tunnel", r["tunnel"]-wall-r["bearing"])
    fit("shaft / tunnel", r["tunnel"]-wall-r["shaft"])
    fit("rear bearing / rotor", z["rotor_start"]-z["brg_rear"]-.3*r["bearing"])
    rotor_in = r["turb_in"]
    if s["turbine_arch_type"] == "mixed_flow_1stage":
        rotor_in += 500*s["rad_b4_inlet_m"]*np.cos(np.radians(55))
    fit("rotor / shroud", r["shroud"]-max(r["turb_tip"],rotor_in)-1000*s["turb_tip_cl_cold_radial_m"])
    fit("shroud / OD_max", r["case"]-r["shroud"])
    for k in ("comp_tip_cl_cold_exit_m", "comp_tip_cl_cold_inducer_m", "turb_tip_cl_cold_radial_m"):
        fit(k, 1000*s[k])
    return tuple(warnings)


def validate(s, layout, parts, flow):
    reasons = []
    if not flow.valid_for_cad or not flow.converged:
        reasons.extend(flow.blocking_reasons or ("invalid_throughflow",))
    if not s["coupled_mda_converged"]:
        reasons.append("mda_not_converged")
    closed = all(p.watertight_2manifold for p in parts.values())
    local = tuple(err for p in parts.values() for err in p.local_intersections)
    if not closed:
        reasons.append("nonmanifold")
    warnings = interference(s, layout)
    return GeometryValidationReport(closed, warnings, local, tuple(dict.fromkeys(reasons+list(local+warnings))))
