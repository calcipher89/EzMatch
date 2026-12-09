"""Synthetic depth scenes for EzDepthMatch's tests: true Planar Z from a small pinhole camera
(ground plane, a standing person, a building, a far hill, sky), the matchmove's CG depth (only
the ground near the camera, the person and the building), and a stand-in ML depth (the true
depth warped into 0-1 by one of several model-like curves, with noise and soft edges).
Plain Python, no images on disk."""
import math
import random

SKY = float("inf")


def scene(w=240, h=135, cam_h=17.0, tilt=0.06, fov=0.9, person_x=0.42, person_z=90.0, frame=0):
    """True Planar Z (scene units, decimetres) per pixel, top row first, and an object id grid
    (0 sky, 1 ground, 2 person, 3 building, 4 hill)."""
    z = [SKY] * (w * h)
    obj = [0] * (w * h)
    f = 0.5 * w / math.tan(0.5 * fov)
    for row in range(h):
        for x in range(w):
            # Camera ray (x right, y up, z forward), pitched down by tilt.
            u = (x + 0.5 - 0.5 * w) / f
            v = (0.5 * h - row - 0.5) / f
            dy = v * math.cos(tilt) - math.sin(tilt)
            dz = v * math.sin(tilt) + math.cos(tilt)
            best, oid = SKY, 0
            # Ground plane y = -cam_h.
            if dy < -1e-6:
                t = cam_h / -dy
                best, oid = t * dz / 1.0, 1
            # Planar Z along the camera axis: for a ray (u, dy, dz) scaled by t, Z = t * dz.
            # Hill: a wall at Z 900-1200 rising to 120 units, wavy.
            zh = 900 + 300 * (0.5 + 0.5 * math.sin(3.0 * u + 0.7))
            t = zh / dz if dz > 0 else SKY
            if t * dz < best and dy * t + cam_h < 120 + 60 * math.sin(5 * u):
                best, oid = zh, 4
            # Building: a box face at Z 260, x from -60 to 10, up to 90 units high.
            zb = 260.0
            t = zb / dz if dz > 0 else SKY
            px, py = u * t, dy * t + cam_h
            if zb < best and -60 <= px <= 10 and 0 <= py <= 90:
                best, oid = zb, 3
            # Person: a 18-unit tall, 5-unit wide column (rounded) at person_z.
            pz = person_z + 0.3 * frame
            pxc = (person_x - 0.5) * pz * w / f
            t = pz / dz if dz > 0 else SKY
            px, py = u * t, dy * t + cam_h
            if pz < best and abs(px - pxc) <= 2.5 and 0 <= py <= 18:
                bulge = math.sqrt(max(0.0, 1 - ((px - pxc) / 2.5) ** 2))
                best, oid = pz - 1.2 * bulge, 2
            z[row * w + x] = best
            obj[row * w + x] = oid
    return z, obj


def cg_render(z, obj, w, h, near_ground=600.0, shift=0, inverse=True):
    """The matchmove's depth: ground nearer than near_ground, the person and the building.
    0 where there is no geometry. inverse=True gives 1/Z (deep-to-image with 1/depth.Z), as at
    Jeff's studio. shift moves the person's silhouette by that many pixels (a matchmove that's off)."""
    out = [0.0] * (w * h)
    for row in range(h):
        for x in range(w):
            i = row * w + x
            o = obj[i]
            src = i
            if o == 2 and shift:
                pass
            if o in (2, 3) or (o == 1 and z[i] < near_ground):
                out[i] = 1.0 / z[src] if inverse else z[src]
    if shift:
        moved = list(out)
        for row in range(h):
            for x in range(w):
                i = row * w + x
                if obj[i] == 2:
                    xs = x + shift
                    if 0 <= xs < w:
                        moved[row * w + xs] = out[i]
        out = moved
    return out


WARPS = {
    # name: ML from true Z (before normalising to 0-1), rising with distance unless flipped.
    "affine depth": lambda z: z,
    "affine disparity": lambda z: -1.0 / z,
    "log": lambda z: math.log(z),
    "power 0.3": lambda z: z ** 0.3,
}


def ml_render(z, obj, w, h, warp="power 0.3", noise=0.01, soft=1, near_is_one=False, seed=1,
              bias=None, norm=None):
    """Stand-in ML depth, 0-1. Sky is 1 (far). noise is a fraction of the 0-1 range; soft blurs
    by that many pixels (box), which softens silhouettes as ML models do. bias: {object id:
    relative depth error} fed into the warp (an object the model gets wrong). norm: (lo, hi) of
    the warped range, so a sequence can share or change its normalisation."""
    fn = WARPS[warp]
    rnd = random.Random(seed)
    vals = [fn(zz * (1 + (bias or {}).get(o, 0.0))) if zz != SKY else None for zz, o in zip(z, obj)]
    finite = [v for v in vals if v is not None]
    lo, hi = norm if norm else (min(finite), max(finite))
    m = [min(1.0, (v - lo) / (hi - lo)) if v is not None else 1.0 for v in vals]
    if soft:
        b = list(m)
        for row in range(h):
            for x in range(w):
                acc, n = 0.0, 0
                for dy in range(-soft, soft + 1):
                    for dx in range(-soft, soft + 1):
                        xx, yy = x + dx, row + dy
                        if 0 <= xx < w and 0 <= yy < h:
                            acc += m[yy * w + xx]
                            n += 1
                b[row * w + x] = acc / n
        m = b
    m = [min(1.0, max(0.0, v + rnd.gauss(0, noise))) if v < 1.0 else 1.0 for v in m]
    if near_is_one:
        m = [1.0 - v for v in m]
    return m


def warped_range(z, warp):
    fn = WARPS[warp]
    finite = [fn(v) for v in z if v != SKY]
    return min(finite), max(finite)
