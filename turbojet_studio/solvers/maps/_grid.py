"""Rectangular speedlines. Boundary values support solver probes only."""
from bisect import bisect_right
from enum import Enum
import hashlib
import json
import math
from collections.abc import Mapping


class MapSource(str, Enum):
    ANALYTICAL = "analytical"
    CFD = "cfd"
    RIG_TEST = "rig_test"


def plain(value):
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


def digest(value):
    data = json.dumps(plain(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def axis(values):
    a = tuple(map(float, values))
    if len(a) < 2 or not all(map(math.isfinite, a)) or any(x >= y for x,y in zip(a,a[1:])):
        raise ValueError("Expected at least two strictly increasing finite coordinates")
    return a


def matrix(rows, x, y, lo=0., hi=math.inf, *, inclusive=False):
    a = tuple(tuple(map(float, row)) for row in rows)
    if (len(a) != len(x) or any(len(r) != len(y) for r in a)
            or any(not (math.isfinite(v) and (v >= lo if inclusive else v > lo) and v <= hi) for r in a for v in r)):
        raise ValueError("Invalid map shape or physical value")
    return a


def bracket(a, value):
    if not math.isfinite(value):
        raise ValueError("Nonfinite map coordinate")
    i = max(0, min(len(a)-2, bisect_right(a, value)-1))
    weight = (value-a[i]) / (a[i+1]-a[i])
    return i, min(1., max(0., weight)), not 0 <= weight <= 1


def lerp(a,b,w):
    return a*(1-w) + b*w


def interpolate(rows, bx, by):
    i, u, _ = bx
    j, v, _ = by
    return lerp(lerp(rows[i][j], rows[i][j+1], v), lerp(rows[i+1][j], rows[i+1][j+1], v), u)


class MapData:
    @property
    def map_sha256(self):
        return digest(self.to_dict())
