"""Vectorized surfaces of revolution and structured blade lofts in cylindrical coordinates."""
from dataclasses import dataclass
import numpy as np


@dataclass
class Shell:
    triangles: np.ndarray
    issues: tuple = ()


def xyz(radius, theta, z):
    return np.stack(np.broadcast_arrays(radius*np.cos(theta), radius*np.sin(theta), z), axis=-1)


def quads(a, b, c, d):
    return np.stack((a, b, c, a, c, d), axis=-2).reshape(-1, 3, 3)


def band(a, b):
    """Bridge two closed loops."""
    return quads(a, np.roll(a, -1, axis=-2), np.roll(b, -1, axis=-2), b)


def profile_crosses(profile):
    # Test non-neighbouring segments of the closed meridional polygon.
    a = np.asarray(profile, float)
    b = np.roll(a, -1, axis=0)
    i, j = np.triu_indices(len(a), 2)
    def side(p, q, t):
        u, v = q-p, t-p
        return u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]
    return bool(np.any((side(a[i], b[i], a[j])*side(a[i], b[i], b[j]) < 0) &
                       (side(a[j], b[j], a[i])*side(a[j], b[j], b[i]) < 0)))


def revolve(profile, n, *, count=1, offset=0.):
    """Closed (z,r) polygon. A pole has a single vertex and a triangle fan."""
    z, r = np.array(profile, float).T
    points = xyz(r[:, None], np.arange(n)*(2*np.pi/n), z[:, None])
    tri = band(points, np.roll(points, -1, axis=0)).reshape(len(r), n, 2, 3, 3)
    keep = np.stack((r != 0, np.roll(r, -1) != 0), axis=1)
    tri = tri.transpose(0, 2, 1, 3, 4)[keep].reshape(-1, 3, 3)
    if offset:
        t = 2*np.pi*np.arange(count)/count
        delta = xyz(offset, t, 0.)
        tri = (tri[None] + delta[:, None, None]).reshape(-1, 3, 3)
    issues = ("profile crossing",) if profile_crosses(profile) or np.any(r < 0) else ()
    return Shell(tri, issues)


def tube(z0, z1, inner, outer, n, **kwargs):
    return revolve([(z0, inner), (z0, outer), (z1, outer), (z1, inner)], n, **kwargs)


def span_data(row, t, *, sweep=0., wedge=False):
    # Throughflow sections ordered hub -> shroud. Preserve end metal angles by
    # integrating a quadratic correction to the section wrap along the chord.
    wrap, beta_in, beta_out, thick = np.array([
        (s.wrap_angle_deg, s.beta_blade_in_deg, s.beta_blade_out_deg, s.thickness_m*1000)
        for s in row]).T[:, None, :]
    angle = np.radians(wrap*t + .24*(beta_in-beta_out)*t*(1-t) + sweep*t*t)
    thickness = thick*(.24 + .76*(t if wedge else np.sin(np.pi*t)))
    return angle, thickness


def local_skin_crossing(low, high):
    """Intersect edges of each cell with its opposite skin (one periodic sector).

    Vectorized segment/triangle test, including both tessellation diagonals.
    This is local to each blade cell, not a global triangle-pair search.
    """
    def cells(x):
        return quads(x[:-1,:-1], x[1:,:-1], x[1:,1:], x[:-1,1:]).reshape(-1,2,3,3)
    a, b = cells(low), cells(high)
    edges = np.concatenate((a,b))
    targets = np.concatenate((b,a))
    x = edges.reshape(-1,6,1,3)
    d = np.roll(edges,-1,axis=2).reshape(x.shape)-x
    t0, t1, t2 = targets.transpose(2,0,1,3)[:, :, None]
    e1, e2 = t1-t0, t2-t0
    def dot(p,q):
        return np.einsum("...i,...i->...",p,q)
    p = np.cross(d, e2)
    det = dot(e1,p)
    q = np.cross(x-t0, e1)
    with np.errstate(divide="ignore", invalid="ignore"):
        u = dot(x-t0,p)/det
        v = dot(d,q)/det
        w = dot(e2,q)/det
    return bool(np.any((np.abs(det)>1e-10) & (u>=0) & (v>=0) & (u+v<=1) & (w>0) & (w<1)))


def loft(row, radii, axial, count, *, sweep=0., splitters=0, bore=None,
         wedge=False, scallop=0.):
    """Join blade skins to a perforated platform sharing the exact root edges.

    Axes are blade, chord, span, side and XYZ. Inactive splitter stations
    receive platform faces instead of blade faces. Stators are capped at root.
    """
    m, h = radii.shape
    t = np.linspace(0., 1., m)[:, None]
    angle, width = span_data(row, t, sweep=sweep, wedge=wedge)
    total = count + splitters
    pitch = 2*np.pi/total
    centres = pitch*np.arange(total)[:, None, None]
    angles = centres + angle
    half = width/(2*radii)
    a, b = (xyz(radii, angles + sign*half, axial) for sign in (-1, 1))
    issues = []
    if local_skin_crossing(a[0], b[0]):
        issues.append("pressure/suction side intersection")
    if np.any(2*half >= pitch):
        issues.append("blade pitch overlap")
    # A sign reversal in a meridional cell folds the loft back through itself.
    dr, dz = np.diff(radii, axis=0), np.diff(axial, axis=0)
    sr, sz = np.diff(radii, axis=1), np.diff(axial, axis=1)
    for k in (0, 1):
        for j in (0, 1):
            jac = dz[:, k:k+h-1]*sr[j:j+m-1] - dr[:, k:k+h-1]*sz[j:j+m-1]
            if np.any(jac <= 0):
                issues.append("folded blade section")
    first = np.zeros(total, dtype=int)
    if splitters:
        first[np.floor((np.arange(splitters)+.5)*total/splitters).astype(int)] = (m-1)//2
    active = np.arange(m-1) >= first[:, None]
    faces = []
    for side, reverse in ((b, False), (a, True)):
        u, v = side[:, :-1][active], side[:, 1:][active]
        skin = quads(u[:, :-1], v[:, :-1], v[:, 1:], u[:, 1:])
        faces.append(skin[:, ::-1] if reverse else skin)
    # Tip, leading and trailing edges.
    faces.append(quads(a[:, :-1, -1][active], b[:, :-1, -1][active],
                       b[:, 1:, -1][active], a[:, 1:, -1][active]))
    for idx, rev in ((first, False), (-1, True)):
        u, v = a[np.arange(total), idx], b[np.arange(total), idx]
        cap = quads(u[:, :-1], v[:, :-1], v[:, 1:], u[:, 1:])
        faces.append(cap[:, ::-1] if rev else cap)
    u, v = a[:, :, 0], b[:, :, 0]
    root = quads(u[:, :-1], v[:, :-1], v[:, 1:], u[:, 1:]).reshape(total, m-1, 2, 3, 3)
    if bore is None:
        faces.append(root.reshape(-1, 3, 3)[:, ::-1])
    else:
        faces.append(root[~active].reshape(-1, 3, 3))
        mid = xyz(radii[:, 0], angles[:, :, 0]+pitch/2, axial[:, 0])
        for left, right in ((v, mid), (mid, np.roll(u, -1, axis=0))):
            faces.append(quads(left[:, :-1], right[:, :-1], right[:, 1:], left[:, 1:]))
        rims = np.stack((u, v, mid), axis=2).transpose(1, 0, 2, 3).reshape(m, -1, 3)
        theta = np.arctan2(rims[:, :, 1], rims[:, :, 0])
        inner = xyz(bore, theta, np.linspace(axial[0, 0], axial[-1, 0], m)[:, None])
        faces.append(band(inner[1:], inner[:-1]))
        if scallop:
            # Recess between roots with a periodic raised backface.
            back = rims[0].copy()
            back[:, :2] *= .72
            back[2::3, 2] += scallop
            faces.extend([band(inner[0], back), band(back, rims[0])])
        else:
            faces.append(band(inner[0], rims[0]))
        faces.append(band(rims[-1], inner[-1]))
        if bore >= radii[:, 0].min():
            issues.append("hub bore breaks platform")
    return Shell(np.concatenate(faces), tuple(dict.fromkeys(issues)))


def grid(row, intervals):
    t = np.linspace(0, 1, intervals+1)[:, None]
    start, end = np.array([(x.inlet.r, x.outlet.r) for x in row]).T*1000
    return t, start, end


def linear_row(row, count, z0, z1, intervals):
    t, start, end = grid(row, intervals)
    r = start + t*(end-start)
    return loft(row, r, np.broadcast_to(z0+t*(z1-z0), r.shape), count)
