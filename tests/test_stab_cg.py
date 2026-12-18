"""Stabilise with CG (offline): _stab_cg on a synthetic scene whose ML scale drifts per frame. Fake nuke module."""
import math, random, sys, types
sys.path.insert(0, "python")
nk = types.ModuleType("nuke")
nk.GUI = False
nk.frame = lambda f=None: 1
class _U:
    pass
nk.Undo = _U
sys.modules["nuke"] = nk
src = open("python/ezdepthmatch_lib.py").read() + "\n" + open("python/ezdepthmatch_nuke.py").read()
ns = {"__name__": "ezdm"}
exec(compile(src, "ezdm", "exec"), ns)

W = H = 60
random.seed(3)
GAIN = {}
class K:
    def __init__(s, v): s.v = v
    def value(s): return s.v
    def getValue(s): return s.v
class Node:
    def __init__(s, **kw):
        s.k = dict((a, K(b)) for a, b in kw.items())
    def __getitem__(s, k): return s.k[k]
    def input(s, i): return object()
n = Node(ml_scale=1.0, points=8, key_tol=2.5, sky_ml=0.99, edge_margin=4, ml_near=0, cg_kind=0, cg_chan="depth.Z")
frames = list(range(1, 25))
def true_depth(x, r):  # metres; floor in the lower half, wall above
    return 4.0 + 6.0 * (1 - r / float(H - 1)) if r > H // 2 else 12.0 + 0.0 * x

# ML = depth / 20 * gain (the model's per-frame scale); CG covers the lower half only
def grids(n, f, stride=1):
    g = 1.0 + 0.1 * math.sin(f / 3.0)
    ml, cg = [], []
    for r in range(0, H, stride):
        for x in range(0, W, stride):
            z = true_depth(x, r)
            ml.append(z / 20.0 * g * (1 + random.uniform(-0.005, 0.005)))
            cg.append(z if r > H // 2 + 2 else 0.0)
    return ml, cg, None, len(range(0, W, stride)), len(range(0, H, stride))
ns["read_grids"] = grids
ns["_kinds"] = lambda n, ml, cg, w, h: (False, False)
S = 1.0
lock = False
res, rows = ns["_stab_cg"](n, frames, S, False, None, None, [0.6] * len(frames), 1.25)
assert res is not None, rows
print("lock off: typical error %.2f%% worst %.2f%%" % (100 * res["err_med"], 100 * res["worst"][0]))
assert res["err_med"] < 0.015 and res["worst"][0] < 0.03, "error too big"
# lock on: per-frame lock gain removes the drift (ml gain 1/g, no offset)
lg = [(1.0 / (1.0 + 0.1 * math.sin(f / 3.0)), 0.0, 0.0, 0.0) for f in frames]
res, rows = ns["_stab_cg"](n, frames, S, True, lg, None, [0.6] * len(frames), 1.25)
assert res is not None, rows
print("lock on: typical error %.2f%% worst %.2f%%" % (100 * res["err_med"], 100 * res["worst"][0]))
assert res["err_med"] < 0.015 and res["worst"][0] < 0.03
assert res["drift"][0] < 0.025, res["drift"]
# too little CG
ns["read_grids"] = lambda n, f, stride=1: (lambda m, c, h, w, hh: (m, [0.0] * len(c), h, w, hh))(*grids(n, f, stride))
res, rows = ns["_stab_cg"](n, frames, S, False, None, None, [0.6] * len(frames), 1.25)
assert res is None and "stabilised without it" in rows[0][1], rows
print("ALL PASS")
