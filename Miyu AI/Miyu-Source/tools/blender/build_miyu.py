#!/usr/bin/env python3
"""
Miyu 3D character generator — runs inside Blender 4.x (headless `bpy` is enough).

Everything is procedural: body, face, hair, outfit, armature, skin weights, expression
shape keys and animation clips. The result is exported as one GLB (public/assets/miyu.glb)
that the app renders in real time with three.js.

    blender -b -P tools/blender/build_miyu.py            # export GLB
    MIYU_PREVIEW=1 blender -b -P tools/blender/build_miyu.py   # + Cycles preview renders

All credits go to: M-Eleven — Mohamed El-Sayed Abdelfatah (https://github.com/M11-Developer)
"""
import bpy, bmesh, math, os, sys
from math import sin, cos, pi, radians, degrees, exp, sqrt
from mathutils import Vector, Matrix, Quaternion, Euler
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
ASSETS = os.path.join(ROOT, 'public', 'assets')
PREVIEW = os.environ.get('MIYU_PREVIEW', '') == '1'
PREVIEW_DIR = os.environ.get('MIYU_PREVIEW_DIR', os.path.join(ROOT, 'tools', 'blender', 'preview'))
FPS = 30

# ----------------------------------------------------------------------------- palette
def srgb(hexstr, a=1.0):
    h = hexstr.lstrip('#')
    r, g, b = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return (lin(r), lin(g), lin(b), a)

def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(4))

PAL = {
    'skin': '#ffe1d0', 'hair': '#ffffff', 'cardigan': '#f4b4c1', 'blouse': '#fffaf6',
    'skirt': '#2c2834', 'sock': '#fff7f5', 'shoe': '#2c2834', 'ribbon': '#ef86a2',
    'belt': '#1f1c26', 'gold': '#e9c46a', 'eye_white': '#ffffff', 'iris': '#ffffff',
    'pupil': '#4a1830', 'lash': '#2b1d22', 'brow': '#3d2c31', 'mouth_line': '#b0526a',
    'mouth_in': '#7c2a40', 'tongue': '#e58a96', 'blush': '#ff9aa8', 'ear_in': '#f6b3c2',
    'white': '#ffffff', 'sole': '#3a2f36',
}
# the hair material is white: its real colour lives in the vertex colours (root -> highlight -> pink tips)
HAIR = srgb('#4a333b'); HAIR_HI = srgb('#7f5b66'); HAIR_TIP = srgb('#b87890')

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

MATS = {}
def mat(name, alpha=1.0):
    if name in MATS: return MATS[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get('Principled BSDF')
    c = srgb(PAL[name], alpha)
    b.inputs['Base Color'].default_value = c
    b.inputs['Roughness'].default_value = 0.9
    vc = m.node_tree.nodes.new('ShaderNodeVertexColor'); vc.layer_name = 'Col'
    mul = m.node_tree.nodes.new('ShaderNodeMixRGB'); mul.blend_type = 'MULTIPLY'; mul.inputs[0].default_value = 1.0
    mul.inputs[1].default_value = c
    m.node_tree.links.new(vc.outputs['Color'], mul.inputs[2])
    m.node_tree.links.new(mul.outputs['Color'], b.inputs['Base Color'])
    b.inputs['Metallic'].default_value = 0.0
    if alpha < 1.0:
        b.inputs['Alpha'].default_value = alpha
        m.blend_method = 'BLEND'
    m.diffuse_color = c
    MATS[name] = m
    return m
for n in PAL: mat(n, 0.6 if n == 'blush' else 1.0)

# ----------------------------------------------------------------------------- mesh builder
class MB:
    def __init__(self, name):
        self.name = name; self.v = []; self.f = []; self.fm = []; self.col = []; self.meta = []; self.chain = []; self.mats = []
    def add(self, verts, faces, material, col=(1, 1, 1, 1), meta=None, chain=None):
        base = len(self.v)
        self.v.extend([tuple(v) for v in verts])
        for fc in faces:
            self.f.append(tuple(base + i for i in fc)); self.fm.append(material)
        if material not in self.mats: self.mats.append(material)
        self.col.extend(col if isinstance(col, list) else [col] * len(verts))
        self.meta.extend(meta if meta is not None else [None] * len(verts))
        self.chain.extend(chain if chain is not None else [None] * len(verts))
    def build(self, smooth=True, recalc=True):
        me = bpy.data.meshes.new(self.name)
        me.from_pydata(self.v, [], self.f); me.update()
        for m in self.mats: me.materials.append(MATS[m])
        idx = {m: i for i, m in enumerate(self.mats)}
        me.polygons.foreach_set('material_index', [idx[m] for m in self.fm])
        ca = me.color_attributes.new('Col', 'FLOAT_COLOR', 'POINT')
        ca.data.foreach_set('color', [c for col in self.col for c in col])
        if any(m is not None for m in self.chain):
            at = me.attributes.new('chain_t', 'FLOAT', 'POINT')
            at.data.foreach_set('value', [float(m[1]) if m is not None else 0.0 for m in self.chain])
            ai = me.attributes.new('chain_i', 'FLOAT', 'POINT')
            ai.data.foreach_set('value', [float(m[0]) if m is not None else 0.0 for m in self.chain])
        me.color_attributes.active_color = ca
        me.color_attributes.render_color_index = 0
        if smooth: me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        me.update()
        ob = bpy.data.objects.new(self.name, me)
        scene.collection.objects.link(ob)
        if recalc:
            bm = bmesh.new(); bm.from_mesh(me)
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
            bm.to_mesh(me); bm.free()
        return ob

def compact(verts, faces):
    """drop unused vertices and remap faces"""
    used = sorted({i for fc in faces for i in fc}); remap = {old: new for new, old in enumerate(used)}
    return [verts[i] for i in used], [tuple(remap[i] for i in fc) for fc in faces]

def orient(verts, faces, want=Vector((0, -1, 0))):
    """make the faces point along `want` (flat decals on the face)"""
    for fc in faces:
        a, b, c = (Vector(verts[i]) for i in fc[:3])
        n = (b - a).cross(c - a)
        if n.length > 1e-12:
            if n.dot(want) < 0: return [tuple(reversed(f)) for f in faces]
            return faces
    return faces

def catmull(pts, samples=6):
    P = [Vector(p) for p in pts]; out = []; n = len(P)
    for i in range(n - 1):
        p0 = P[max(i - 1, 0)]; p1 = P[i]; p2 = P[i + 1]; p3 = P[min(i + 2, n - 1)]
        for s in range(samples):
            t = s / samples; t2 = t * t; t3 = t2 * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(P[-1].copy())
    return out

def interp(pairs, u):
    """piecewise smooth interpolation of [(u, value), ...]"""
    if u <= pairs[0][0]: return pairs[0][1]
    for (u0, v0), (u1, v1) in zip(pairs, pairs[1:]):
        if u <= u1:
            t = (u - u0) / max(1e-9, u1 - u0); t = t * t * (3 - 2 * t)
            return v0 + (v1 - v0) * t
    return pairs[-1][1]

def tube(mb, ctrl, wfn, tfn, material, color_fn=None, segs=10, samples=6, up=None, cap=True, chain=None):
    """Elliptical tube along a smoothed path. wfn/tfn: width/thickness radius over u in [0,1]."""
    path = catmull(ctrl, samples); n = len(path); rings = []; cols = []; metas = []
    for i, p in enumerate(path):
        u = i / (n - 1)
        T = (path[min(i + 1, n - 1)] - path[max(i - 1, 0)]).normalized()
        upv = up(p) if callable(up) else (Vector(up) if up is not None else Vector((0, 0, 1)))
        N = upv - T * upv.dot(T)
        if N.length < 1e-6: N = T.orthogonal()
        N.normalize(); B = T.cross(N).normalized()
        w = max(wfn(u), 0.0006); th = max(tfn(u), 0.0006)
        ring = [p + B * (w * cos(2 * pi * k / segs)) + N * (th * sin(2 * pi * k / segs)) for k in range(segs)]
        rings.append(ring)
        c = color_fn(u, p) if color_fn else (1, 1, 1, 1)
        cols.extend([c] * segs)
        metas.extend([(chain, u * (len(ctrl) - 1)) if chain is not None else None] * segs)
    verts = [v for ring in rings for v in ring]; faces = []
    for i in range(n - 1):
        for k in range(segs):
            a = i * segs + k; b = i * segs + (k + 1) % segs; c = (i + 1) * segs + (k + 1) % segs; d = (i + 1) * segs + k
            faces.append((a, d, c, b))
    if cap:
        c0 = len(verts); verts.append(path[0].copy()); cols.append(cols[0]); metas.append(metas[0])
        c1 = len(verts); verts.append(path[-1].copy()); cols.append(cols[-1]); metas.append(metas[-1])
        for k in range(segs):
            faces.append((c0, k, (k + 1) % segs))
            faces.append((c1, (n - 1) * segs + (k + 1) % segs, (n - 1) * segs + k))
    mb.add(verts, faces, material, cols, None, metas)
    return n

def lathe(mb, profile, material, segs=28, sx=1.0, sy=1.0, radial=None, color_fn=None, cap_bottom=False, cap_top=False, a0=0.0, a1=2 * pi, zfn=None, offset=None):
    """Surface of revolution around Z. profile: [(r, z), ...] bottom -> top."""
    closed = abs((a1 - a0) - 2 * pi) < 1e-6
    cnt = segs if closed else segs + 1
    verts = []; cols = []; faces = []
    for j, (r, z) in enumerate(profile):
        for k in range(cnt):
            a = a0 + (a1 - a0) * k / segs
            m = radial(a, j) if radial else 1.0
            zz = z + (zfn(a, j) if zfn else 0.0)
            verts.append(Vector((r * m * cos(a) * sx, r * m * sin(a) * sy, zz)) + (offset or Vector((0, 0, 0))))
            cols.append(color_fn(a, j) if color_fn else (1, 1, 1, 1))
    for j in range(len(profile) - 1):
        for k in range(segs):
            k2 = (k + 1) % cnt if closed else k + 1
            faces.append((j * cnt + k, j * cnt + k2, (j + 1) * cnt + k2, (j + 1) * cnt + k))
    if cap_bottom and closed:
        c = len(verts); verts.append(Vector((0, 0, profile[0][1]))); cols.append(cols[0])
        for k in range(segs): faces.append((c, (k + 1) % cnt, k))
    if cap_top and closed:
        c = len(verts); verts.append(Vector((0, 0, profile[-1][1]))); cols.append(cols[-1])
        b = (len(profile) - 1) * cnt
        for k in range(segs): faces.append((c, b + k, b + (k + 1) % cnt))
    mb.add(verts, faces, material, cols)

def sphere_mesh(nu=32, nv=20):
    verts = [Vector((0, 0, 1))]
    for j in range(1, nv):
        th = pi * j / nv
        for i in range(nu):
            ph = 2 * pi * i / nu
            verts.append(Vector((sin(th) * cos(ph), sin(th) * sin(ph), cos(th))))
    verts.append(Vector((0, 0, -1)))
    faces = []
    for i in range(nu): faces.append((0, 1 + i, 1 + (i + 1) % nu))
    for j in range(nv - 2):
        for i in range(nu):
            a = 1 + j * nu + i; b = 1 + j * nu + (i + 1) % nu; c = 1 + (j + 1) * nu + (i + 1) % nu; d = 1 + (j + 1) * nu + i
            faces.append((a, d, c, b))
    last = len(verts) - 1; base = 1 + (nv - 2) * nu
    for i in range(nu): faces.append((last, base + (i + 1) % nu, base + i))
    return verts, faces

def ellipsoid(mb, center, radii, material, nu=20, nv=12, col=(1, 1, 1, 1), flat_z=None, rot=None):
    v, f = sphere_mesh(nu, nv)
    out = []
    for p in v:
        q = Vector((p.x * radii[0], p.y * radii[1], p.z * radii[2]))
        if rot is not None: q = rot @ q
        q = q + Vector(center)
        if flat_z is not None: q.z = max(q.z, flat_z)
        out.append(q)
    mb.add(out, f, material, col)

def heart(mb, center, size, material, thickness=0.006, rot_z=0.0, tilt=0.0):
    """Extruded heart facing -Y."""
    n = 28; front = []; back = []
    for i in range(n):
        t = 2 * pi * i / n
        x = 16 * sin(t) ** 3 / 17.0
        z = (13 * cos(t) - 5 * cos(2 * t) - 2 * cos(3 * t) - cos(4 * t)) / 17.0
        p = Vector((x * size, 0, z * size))
        p.rotate(Euler((tilt, 0, rot_z)))
        front.append(Vector(center) + p + Vector((0, -thickness / 2, 0)))
        back.append(Vector(center) + p + Vector((0, thickness / 2, 0)))
    verts = front + back + [Vector(center) + Vector((0, -thickness / 2, 0)), Vector(center) + Vector((0, thickness / 2, 0))]
    faces = []
    cf = len(front) * 2; cb = cf + 1
    for i in range(n):
        j = (i + 1) % n
        faces.append((cf, i, j)); faces.append((cb, n + j, n + i)); faces.append((i, n + i, n + j, j))
    mb.add(verts, faces, material)

def bow(mb, center, size, material, facing=Vector((0, -1, 0)), tails=True):
    """A ribbon bow: two wings, a knot and two tails."""
    c = Vector(center)
    right = Vector((1, 0, 0))
    upv = Vector((0, 0, 1))
    for s in (-1, 1):
        rot = Euler((0, s * radians(-22), 0)).to_matrix()
        ellipsoid(mb, c + right * (s * size * 0.62) + upv * (size * 0.06), (size * 0.60, size * 0.20, size * 0.42), material, nu=14, nv=8, rot=rot)
    ellipsoid(mb, c, (size * 0.22, size * 0.24, size * 0.26), material, nu=12, nv=8)
    if tails:
        for s in (-1, 1):
            tube(mb, [c + Vector((s * size * 0.10, 0, -size * 0.1)), c + Vector((s * size * 0.32, 0, -size * 0.75)), c + Vector((s * size * 0.42, 0, -size * 1.35))],
                 lambda u: size * 0.22 * (1 - 0.35 * u), lambda u: size * 0.05, material, segs=8, samples=4, up=facing)

def solidify(ob, thickness, offset=1.0):
    bm = bmesh.new(); bm.from_mesh(ob.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=thickness)
    bm.to_mesh(ob.data); bm.free()
    ob.data.update()

# ----------------------------------------------------------------------------- head
HEAD_C = Vector((0, 0, 0.845))
def head_shape(p, scale=1.0):
    x, y, z = p
    t = max(0.0, -z)
    kx = 1 - 0.40 * t ** 1.8
    front = y < 0
    ky = (1 - 0.20 * t ** 2.0) if front else (1 - 0.42 * t ** 1.5)
    cheek = exp(-((z + 0.30) / 0.22) ** 2) * (0.6 if front else 0.2)
    X = x * 0.160 * kx * (1 + 0.05 * cheek)
    Y = y * 0.150 * ky * (0.94 if front else 1.0)
    Z = z * 0.150
    if front: Y -= 0.012 * t ** 2
    return HEAD_C + Vector((X, Y, Z)) * scale

def on_head(az_deg, el_deg, offset=0.0, scale=1.0):
    """az: 0 = front (-Y), +90 = character's left (+X); el: elevation."""
    az = radians(az_deg); el = radians(el_deg)
    d = Vector((sin(az) * cos(el), -cos(az) * cos(el), sin(el)))
    p = head_shape(d, scale)
    return p + (p - HEAD_C).normalized() * offset

def back_dir(psi_deg, el_deg, offset=0.0):
    """psi: 0 = back (+Y), +90 = left (+X)."""
    return on_head(180 - psi_deg, el_deg, offset)

parts = []          # (object, weight spec)

# head skin
sv, sf = sphere_mesh(48, 32)
mb = MB('Head')
mb.add([head_shape(p) for p in sv], sf, 'skin')
head = mb.build()
parts.append((head, ('bone', 'head')))
HEAD_BVH = BVHTree.FromPolygons([tuple(v.co) for v in head.data.vertices], [tuple(p.vertices) for p in head.data.polygons])

def proj(x, z, off=0.0):
    hit = HEAD_BVH.ray_cast(Vector((x, -1.0, z)), Vector((0, 1, 0)))
    y = hit[0].y if hit[0] is not None else -0.14
    return Vector((x, y - off, z))

# ----------------------------------------------------------------------------- eyes
EYE_X, EYE_Z = 0.064, 0.826
EYE_RX, EYE_RZ = 0.037, 0.043
IRIS_RX, IRIS_RZ = 0.031, 0.040
def eye_local(u, dz, s):
    """u>0 is the outer side. Applies the slight cat-eye tilt."""
    return (s * EYE_X + s * u, EYE_Z + dz + 0.10 * u)

def disc_pts(cx, cz, rx, rz, rings=4, segs=28, s=1, tilt=True, off=0.0, super_top=1.0):
    pts = [(cx, cz, 0.0)]
    for r in range(1, rings + 1):
        f = r / rings
        for k in range(segs):
            a = 2 * pi * k / segs
            x = cx + rx * f * cos(a); z = cz + rz * f * sin(a)
            pts.append((x, z, f))
    return pts

def build_eyes():
    mb = MB('Eyes')
    def add_disc(layer, s, cx, cz, rx, rz, off, material, color_fn=None, rings=4, segs=28):
        pts = disc_pts(cx, cz, rx, rz, rings, segs)
        verts = []; cols = []
        for (u, dz, f) in pts:
            x, z = eye_local(u, dz, s)
            verts.append(proj(x, z, off)); cols.append(color_fn(u - cx, dz - cz, f) if color_fn else (1, 1, 1, 1))
        faces = []
        for k in range(segs): faces.append((0, 1 + k, 1 + (k + 1) % segs))
        for r in range(rings - 1):
            for k in range(segs):
                a_ = 1 + r * segs + k; b_ = 1 + r * segs + (k + 1) % segs; c_ = 1 + (r + 1) * segs + (k + 1) % segs; d_ = 1 + (r + 1) * segs + k
                faces.append((a_, d_, c_, b_))
        mb.add(verts, orient(verts, faces), material, cols, [(layer, s, u, dz, 0.0, off) for (u, dz, f) in pts])

    def add_ribbon(layer, s, curve, off, material, color=(1, 1, 1, 1)):
        verts = []; m = []
        for (u, dz, th, na) in curve:
            for e in (0, 1):
                x, z = eye_local(u + e * th * cos(na), dz + e * th * sin(na), s)
                verts.append(proj(x, z, off)); m.append((layer, s, u, dz, float(e), off))
        faces = []
        for i in range(len(curve) - 1):
            a_ = i * 2; faces.append((a_, a_ + 1, a_ + 3, a_ + 2))
        mb.add(verts, orient(verts, faces), material, color, m)

    white = srgb('#ffffff'); shade = srgb('#e6d3dc')
    iris_top = srgb('#8f2f58'); iris_mid = srgb('#e0608a'); iris_low = srgb('#ffb3c6'); rim = srgb('#6e2244')
    def sclera_col(u, dz, f): return mix(white, shade, max(0.0, min(1.0, (dz / EYE_RZ - 0.25) / 0.75)))
    def iris_col(u, dz, f):
        h = max(-1.0, min(1.0, dz / IRIS_RZ))          # -1 bottom .. 1 top
        c = mix(iris_low, iris_mid, (h + 1) / 2); c = mix(c, iris_top, max(0.0, (h - 0.15) / 0.85))
        return mix(c, rim, max(0.0, (f - 0.78) / 0.22) * 0.85)

    for s in (1, -1):
        add_disc('sclera', s, 0, 0, EYE_RX, EYE_RZ, 0.0012, 'eye_white', sclera_col, rings=4, segs=32)
        add_disc('iris', s, 0, -0.003, IRIS_RX, IRIS_RZ, 0.0024, 'iris', iris_col, rings=5, segs=32)
        add_disc('pupil', s, 0, -0.003, 0.013, 0.020, 0.0034, 'pupil', None, rings=2, segs=20)
        # highlights share one light direction in world space
        for (hx, hz, hr) in ((-0.012, 0.013, 0.0090), (0.010, -0.016, 0.0045)):
            add_disc('hl', s, s * hx, hz, hr, hr, 0.0046, 'eye_white', None, rings=2, segs=16)
        # upper lash: thick arc with a small outer flick
        curve = []
        n = 30
        for i in range(n + 1):
            th = radians(208 - (228 * i / n))            # inner-lower -> top -> outer
            u = (EYE_RX + 0.0025) * cos(th); dz = (EYE_RZ + 0.0035) * sin(th)
            k = i / n
            thick = 0.0022 + 0.0062 * sin(pi * min(1.0, k * 1.15)) ** 0.8
            if k > 0.9: thick *= 0.55
            curve.append((u, dz, thick, th))
        u, dz, th_, na = curve[-1]
        curve.append((u + 0.007, dz + 0.008, 0.0012, radians(20)))
        add_ribbon('lash', s, curve, 0.0056, 'lash')
        curve = []
        for i in range(11):
            th = radians(322 - 44 * i / 10)
            curve.append(((EYE_RX + 0.0015) * cos(th), (EYE_RZ + 0.0025) * sin(th), 0.0016 * sin(pi * i / 10) + 0.0005, th))
        add_ribbon('lower', s, curve, 0.0050, 'lash')
    return mb

eye_mb = build_eyes()
eyes = eye_mb.build(recalc=False)
parts.append((eyes, ('bone', 'head')))

def eye_targets(kind):
    out = []
    for (layer, s, u, dz, e, off) in eye_mb.meta:
        if kind in ('blink', 'happy'):
            uu = max(-EYE_RX, min(EYE_RX, u))
            f = 1 - (uu / EYE_RX) ** 2
            if kind == 'blink':
                zc = -0.016 - 0.009 * f; tdir = -1.0
            else:
                zc = -0.010 + 0.016 * f; tdir = 1.0
            if layer == 'lash':
                zt = zc + tdir * e * 0.0068 * (0.35 + 0.65 * f)
                x, z = eye_local(uu, zt, s)
            else:
                x, z = eye_local(uu, zc, s)
            out.append(proj(x, z, off if layer == 'lash' else 0.0012))
        elif kind in ('left', 'right', 'up', 'down'):
            if layer in ('iris', 'pupil', 'hl'):
                du = {'left': -0.0085, 'right': 0.0085}.get(kind, 0.0)
                dz2 = {'up': 0.0065, 'down': -0.0065}.get(kind, 0.0)
                x, z = eye_local(u + s * du, dz + dz2, s)
                out.append(proj(x, z, off))
            else:
                out.append(None)
        elif kind == 'wide':
            x, z = eye_local(u * 1.07, dz * 1.08, s)
            out.append(proj(x, z, off))
        else:
            out.append(None)
    return out

eyes.shape_key_add(name='Basis', from_mix=False)
for kind, name in (('blink', 'Blink'), ('happy', 'Happy'), ('left', 'LookLeft'), ('right', 'LookRight'), ('up', 'LookUp'), ('down', 'LookDown'), ('wide', 'Wide')):
    kb = eyes.shape_key_add(name=name, from_mix=False)
    for i, co in enumerate(eye_targets(kind)):
        if co is not None: kb.data[i].co = co

# ----------------------------------------------------------------------------- brows
BROW_OFF = 0.029
def build_brows():
    mb = MB('Brows')
    for s in (1, -1):
        curve = []
        n = 14
        for i in range(n + 1):
            k = i / n; u = -0.030 + 0.066 * k
            dz = 0.0045 * (1 - ((u - 0.002) / 0.034) ** 2)
            curve.append((u, dz, 0.0034 * (1 - 0.65 * k) + 0.0006, radians(90)))
        verts = []; meta = []
        for (u, dz, th, na) in curve:
            for e in (0, 1):
                x = s * EYE_X + s * u; z = 0.899 + dz + e * th
                verts.append(proj(x, z, BROW_OFF)); meta.append((s, u, e * th))
        faces = [(i * 2, i * 2 + 1, i * 2 + 3, i * 2 + 2) for i in range(n)]
        mb.add(verts, orient(verts, faces), 'brow', (1, 1, 1, 1), meta)
    return mb
brow_mb = build_brows(); brows = brow_mb.build(recalc=False)
parts.append((brows, ('bone', 'head')))
brows.shape_key_add(name='Basis', from_mix=False)
for name, fn in (('Up', lambda s, u, e: (0, 0.009)), ('Sad', lambda s, u, e: (0.004 * u / 0.034, 0.009 * (1 - (u + 0.030) / 0.066) - 0.004 * (u + 0.030) / 0.066)), ('Angry', lambda s, u, e: (0, -0.010 * (1 - (u + 0.030) / 0.066) + 0.003 * (u + 0.030) / 0.066))):
    kb = brows.shape_key_add(name=name, from_mix=False)
    for i, (s, u, e) in enumerate(brow_mb.meta):
        dx, dz = fn(s, u, e)
        x = s * EYE_X + s * (u + dx); z = 0.899 + dz + e
        kb.data[i].co = proj(x, z, BROW_OFF)

# ----------------------------------------------------------------------------- mouth
MOUTH_Z = 0.752; MOUTH_W = 0.020
def mouth_line(u, bow=0.0055):
    return MOUTH_Z - bow * (1 - (u / MOUTH_W) ** 2)
def build_mouth():
    mb = MB('Mouth'); meta = []
    # interior disc (collapsed onto the smile line in the Basis shape)
    rings = 4; segs = 24; pts = [(0, 0, 0.0)]
    for r in range(1, rings + 1):
        for k in range(segs):
            a = 2 * pi * k / segs
            pts.append((cos(a) * r / rings, sin(a) * r / rings, r / rings))
    verts = []; cols = []
    for (a, b, f) in pts:
        verts.append(proj(a * MOUTH_W, mouth_line(a * MOUTH_W), 0.0016)); cols.append((1, 1, 1, 1)); meta.append(('in', a, b, f))
    faces = [(0, 1 + k, 1 + (k + 1) % segs) for k in range(segs)]
    for r in range(rings - 1):
        for k in range(segs):
            a_ = 1 + r * segs + k; b_ = 1 + r * segs + (k + 1) % segs; c_ = 1 + (r + 1) * segs + (k + 1) % segs; d_ = 1 + (r + 1) * segs + k
            faces.append((a_, d_, c_, b_))
    mb.add(verts, orient(verts, faces), 'mouth_in', cols, meta)
    # tongue
    pts2 = [(0, 0, 0.0)] + [(cos(2 * pi * k / 16) * f, sin(2 * pi * k / 16) * f, f) for f in (0.5, 1.0) for k in range(16)]
    verts = [proj(a * MOUTH_W, mouth_line(a * MOUTH_W), 0.0022) for (a, b, f) in pts2]
    faces = [(0, 1 + k, 1 + (k + 1) % 16) for k in range(16)] + [(1 + k, 1 + 16 + k, 1 + 16 + (k + 1) % 16, 1 + (k + 1) % 16) for k in range(16)]
    mb.add(verts, orient(verts, faces), 'tongue', (1, 1, 1, 1), [('tongue', a, b, f) for (a, b, f) in pts2])
    # lip line ribbon
    n = 20; verts = []; meta = []
    for i in range(n + 1):
        u = -MOUTH_W + 2 * MOUTH_W * i / n
        th = 0.0030 * sin(pi * i / n) ** 0.6 + 0.0008
        for e in (-1, 1):
            verts.append(proj(u, mouth_line(u) + e * th, 0.0030)); meta.append(('line', u, e * th))
    faces = [(i * 2, i * 2 + 1, i * 2 + 3, i * 2 + 2) for i in range(n)]
    mb.add(verts, orient(verts, faces), 'mouth_line', (1, 1, 1, 1), meta)
    return mb
mouth_mb = build_mouth(); mouth = mouth_mb.build(recalc=False)
parts.append((mouth, ('bone', 'head')))
mouth.shape_key_add(name='Basis', from_mix=False)
def mouth_key(name, rx, rz, zc, bow=None, tongue=(0.55, 0.45)):
    kb = mouth.shape_key_add(name=name, from_mix=False)
    for i, m in enumerate(mouth_mb.meta):
        kind, a, b = m[0], m[1], m[2]
        if kind == 'in':
            top = 1.0 if b > 0 else 0.85
            x = a * rx; z = zc + b * rz * top
            kb.data[i].co = proj(x, z, 0.0016)
        elif kind == 'tongue':
            x = a * rx * tongue[0]; z = zc - rz * tongue[1] + b * rz * 0.42
            kb.data[i].co = proj(x, z, 0.0022)
        else:
            u, e = a, b
            if bow is None:
                if abs(u) < rx:
                    zt = zc + rz * math.sqrt(max(0.0, 1 - (u / rx) ** 2)) * 0.98
                else:
                    zt = zc + (abs(u) - rx) * 0.0
                kb.data[i].co = proj(u, zt + e * 0.5, 0.0030)
            else:
                kb.data[i].co = proj(u, mouth_line(u, bow) + e, 0.0030)
mouth_key('Open', 0.019, 0.0135, MOUTH_Z - 0.0055)
mouth_key('Wide', 0.0245, 0.0062, MOUTH_Z - 0.0030)
mouth_key('Round', 0.0105, 0.0110, MOUTH_Z - 0.0050)
mouth_key('Smile', 0, 0, 0, bow=0.0115)
mouth_key('Frown', 0, 0, 0, bow=-0.0045)

# ----------------------------------------------------------------------------- blush + nose
mb = MB('Face')
for s in (1, -1):
    pts = disc_pts(0, 0, 0.023, 0.016, 2, 20)
    verts = [proj(s * 0.085 + u, 0.772 + dz, 0.0010) for (u, dz, f) in pts]
    faces = [(0, 1 + k, 1 + (k + 1) % 20) for k in range(20)] + [(1 + k, 1 + 20 + k, 1 + 20 + (k + 1) % 20, 1 + (k + 1) % 20) for k in range(20)]
    mb.add(verts, orient(verts, faces), 'blush')
pts = disc_pts(0, 0, 0.0022, 0.0016, 1, 10)
_nv = [proj(u, 0.789 + dz, 0.0010) for (u, dz, f) in pts]
mb.add(_nv, orient(_nv, [(0, 1 + k, 1 + (k + 1) % 10) for k in range(10)]), 'mouth_line')
face = mb.build(recalc=False)
parts.append((face, ('bone', 'head')))

# ----------------------------------------------------------------------------- hair
def hair_color(u, p):
    """dark roots, soft highlight band near the crown, pinkish tips"""
    c = HAIR
    band = exp(-((p.z - 0.955) / 0.018) ** 2)
    c = mix(c, HAIR_HI, 0.45 * band)
    tip = max(0.0, (u - 0.80) / 0.20)
    return mix(c, HAIR_TIP, 0.65 * tip ** 1.2)

hair_mb = MB('Hair')
chains = []   # (name, parent, [points])

# hair cap
sv, sf = sphere_mesh(40, 24)
def cap_line(x): return 0.62 - 1.0 * abs(x) ** 1.6
keep = []
for fc in sf:
    c = sum((sv[i] for i in fc), Vector()) / len(fc)
    window = (c.y < 0.0 and c.z < cap_line(c.x)) or c.z < -0.72
    if not window: keep.append(fc)
# snap the hairline vertices onto the smooth curve so the fringe edge is not stair-stepped
kept_verts = {i for fc in keep for i in fc}
for i in kept_verts:
    p = sv[i]
    if p.y < 0.0 and p.z < cap_line(p.x):
        z = cap_line(p.x); y = -sqrt(max(0.0, 1.0 - p.x * p.x - z * z))
        sv[i] = Vector((p.x, y, z))
cap_v = [head_shape(p, 1.065) for p in sv]
cap_cols = [hair_color(0.0, head_shape(p, 1.065)) for p in sv]
cv, cf = compact(cap_v, keep)
used = sorted({i for fc in keep for i in fc})       # compact() keeps vertices in ascending order
cc = [cap_cols[i] for i in used]
hair_mb.add(cv, cf, 'hair', cc)
cap = hair_mb.build(recalc=True)
solidify(cap, 0.006)
parts.append((cap, ('bone', 'head')))

def radial_up(p): return Vector((p.x, p.y, 0.0001))
def head_up(p): return (p - HEAD_C).normalized()

def add_strand(mb, name, ctrl, w, th, chain_start, chain_bones, up, tip_color=True, samples=6, segs=10):
    n = tube(mb, ctrl, w, th, 'hair', color_fn=hair_color if tip_color else (lambda u, p: hair_color(0.0, p)), segs=segs, samples=samples, up=up,
             meta_fn=lambda u: u * (len(ctrl) - 1))
    return (name, chain_start, chain_bones)

strand_specs = []
# back curtain
mb = MB('HairBack'); back_meta = {}
N_BACK = 11
for i in range(N_BACK):
    psi = -90 + 180 * i / (N_BACK - 1)
    a = 0.150; b = 0.165
    ctrl = [back_dir(psi * 0.45, 76, 0.010), back_dir(psi * 0.9, 32, 0.016), back_dir(psi, -6, 0.020)]
    ztip = 0.40 + 0.035 * sin(i * 1.7)
    for z in (0.70, 0.58, 0.47):
        k = (0.80 - z) / 0.40
        r_extra = 0.012 + 0.030 * k
        x = (a + r_extra) * sin(radians(psi)); y = (b + r_extra) * cos(radians(psi)) + 0.055 * (1 - cos(radians(psi)))
        wave = 0.010 * sin(z * 19 + i * 1.3)
        x += wave * sin(radians(psi)); y += wave * cos(radians(psi))
        ctrl.append(Vector((x, y, z)))
    x = (a + 0.050) * sin(radians(psi)); y = (b + 0.050) * cos(radians(psi)) + 0.055 * (1 - cos(radians(psi)))
    ctrl.append(Vector((x * 0.97, y * 0.97, ztip)))
    wfn = lambda u: interp([(0, 0.040), (0.25, 0.060), (0.55, 0.068), (0.85, 0.050), (1.0, 0.004)], u)
    tfn = lambda u: interp([(0, 0.014), (0.3, 0.020), (0.8, 0.014), (1.0, 0.003)], u)
    tube(mb, ctrl, wfn, tfn, 'hair', color_fn=hair_color, segs=10, samples=6, up=head_up, chain=i)
    chains.append((f'spring_back{i}', 'head', [ctrl[2], ctrl[3], ctrl[4], ctrl[5], ctrl[6]]))
back = mb.build(); parts.append((back, ('chain', 'head', 2, 4, [f'spring_back{i}' for i in range(N_BACK)])))

# bangs
mb = MB('Bangs')
BANG_AZ = [-48, -36, -24, -12, 0, 12, 24, 36, 48]
BANG_TIP = [15, 20, 23, 18, 22, 18, 23, 20, 15]
for i, az in enumerate(BANG_AZ):
    tip_el = BANG_TIP[i]
    ctrl = [on_head(az * 0.30, 80, 0.016), on_head(az * 0.78, 57, 0.017), on_head(az, 36, 0.016), on_head(az * 1.03 + (4 if az >= 0 else -4), tip_el, 0.012)]
    wfn = lambda u: interp([(0, 0.017), (0.30, 0.025), (0.58, 0.022), (0.84, 0.011), (1.0, 0.0015)], u)
    tfn = lambda u: interp([(0, 0.008), (0.5, 0.011), (1.0, 0.002)], u)
    tube(mb, ctrl, wfn, tfn, 'hair', color_fn=lambda u, p: hair_color(0.0, p), segs=16, samples=10, up=head_up, chain=i)
    chains.append((f'spring_bang{i}', 'head', [ctrl[1], ctrl[2], ctrl[3]]))
bangs = mb.build(); parts.append((bangs, ('chain', 'head', 1, 2, [f'spring_bang{i}' for i in range(len(BANG_AZ))])))

# side locks
mb = MB('SideLocks')
for ci, (s, tag) in enumerate(((1, 'L'), (-1, 'R'))):
    ctrl = [on_head(s * 60, 40, 0.020), on_head(s * 67, 6, 0.024), Vector((s * 0.150, -0.062, 0.665)), Vector((s * 0.142, -0.074, 0.545)), Vector((s * 0.126, -0.070, 0.445))]
    wfn = lambda u: interp([(0, 0.020), (0.3, 0.026), (0.75, 0.022), (1.0, 0.003)], u)
    tfn = lambda u: interp([(0, 0.010), (0.4, 0.013), (1.0, 0.003)], u)
    tube(mb, ctrl, wfn, tfn, 'hair', color_fn=hair_color, segs=10, samples=6, up=head_up, chain=ci)
    chains.append((f'spring_side{tag}', 'head', [ctrl[1], ctrl[2], ctrl[3], ctrl[4]]))
sides = mb.build(); parts.append((sides, ('chain', 'head', 1, 3, ['spring_sideL', 'spring_sideR'])))

# cat ears
mb = MB('Ears')
for s, tag in ((1, 'L'), (-1, 'R')):
    ctrl = [Vector((s * 0.074, 0.018, 0.968)), Vector((s * 0.104, 0.010, 1.020)), Vector((s * 0.132, 0.002, 1.070))]
    tube(mb, ctrl, lambda u: interp([(0, 0.056), (0.5, 0.041), (1, 0.004)], u), lambda u: interp([(0, 0.025), (0.5, 0.018), (1, 0.003)], u), 'hair',
         color_fn=lambda u, p: hair_color(0.0, p), segs=14, samples=6, up=Vector((0, 1, 0)))
    ctrl2 = [Vector((s * 0.076, 0.003, 0.978)), Vector((s * 0.102, -0.004, 1.016)), Vector((s * 0.123, -0.008, 1.056))]
    tube(mb, ctrl2, lambda u: interp([(0, 0.037), (0.5, 0.027), (1, 0.003)], u), lambda u: interp([(0, 0.011), (0.5, 0.008), (1, 0.002)], u), 'ear_in',
         segs=12, samples=6, up=Vector((0, 1, 0)))
    ear_ctrl = ctrl
ears = mb.build()
parts.append((ears, ('ears',)))

# hair ribbons
mb = MB('HairRibbons')
for s in (1, -1):
    bow(mb, on_head(s * 74, 30, 0.030), 0.030, 'ribbon', tails=True)
hair_ribbons = mb.build(); parts.append((hair_ribbons, ('bone', 'head')))

# ----------------------------------------------------------------------------- body
mb = MB('Body')
# neck
lathe(mb, [(0.031, 0.612), (0.030, 0.66), (0.031, 0.715)], 'skin', segs=16, cap_bottom=False)
body = mb.build(); parts.append((body, ('zblend', [(0.60, 'chest'), (0.655, 'neck'), (0.715, 'head')])))

# blouse torso
mb = MB('Torso')
lathe(mb, [(0.058, 0.400), (0.057, 0.44), (0.060, 0.47), (0.070, 0.52), (0.078, 0.565), (0.071, 0.598), (0.047, 0.624), (0.031, 0.636)], 'blouse', segs=28, sy=0.78, cap_bottom=True)
torso = mb.build(); parts.append((torso, ('torso', False)))

# cardigan shell (open at the front)
mb = MB('Cardigan')
a_front = -pi / 2; gap = radians(24)
lathe(mb, [(0.086, 0.385), (0.083, 0.42), (0.077, 0.47), (0.085, 0.52), (0.091, 0.565), (0.083, 0.598), (0.056, 0.628)], 'cardigan', segs=30, sy=0.82,
      a0=a_front + gap, a1=a_front + 2 * pi - gap)
card = mb.build(recalc=True); solidify(card, 0.009)
parts.append((card, ('torso', True)))

# sleeves, cuffs, hands
for s, tag in ((1, 'L'), (-1, 'R')):
    mb = MB(f'Sleeve{tag}')
    ctrl = [Vector((s * 0.074, 0.0, 0.590)), Vector((s * 0.108, 0.0, 0.528)), Vector((s * 0.137, 0.0, 0.467)), Vector((s * 0.160, -0.006, 0.405)), Vector((s * 0.173, -0.010, 0.362))]
    rfn = lambda u: interp([(0, 0.040), (0.4, 0.044), (0.8, 0.047), (1.0, 0.040)], u)
    tube(mb, ctrl, rfn, rfn, 'cardigan', segs=14, samples=6, up=Vector((0, 1, 0)))
    # ribbed cuff
    tube(mb, [Vector((s * 0.170, -0.009, 0.372)), Vector((s * 0.178, -0.011, 0.346))], lambda u: 0.037 - 0.004 * u, lambda u: 0.037 - 0.004 * u, 'cardigan', segs=14, samples=2, up=Vector((0, 1, 0)))
    sleeve = mb.build(); parts.append((sleeve, ('auto', ['chest', f'shoulder_{tag}', f'upperarm_{tag}', f'forearm_{tag}'])))
    mb = MB(f'Hand{tag}')
    ellipsoid(mb, (s * 0.184, -0.013, 0.322), (0.021, 0.017, 0.029), 'skin', nu=14, nv=10)
    ellipsoid(mb, (s * 0.172, -0.031, 0.330), (0.008, 0.009, 0.013), 'skin', nu=10, nv=8)
    hand = mb.build(); parts.append((hand, ('bone', f'hand_{tag}')))

# skirt + frill + belt
mb = MB('Skirt')
def pleat(a, j):
    n = 22; x = (a * n / (2 * pi)) % 1.0
    saw = (x * 2 - 1) if x < 0.5 else (3 - x * 2) * 1.0
    depth = 0.060 * (1 - j / 5.0)
    return 1 + depth * (0.5 - abs(saw)) * 1.4
lathe(mb, [(0.152, 0.283), (0.148, 0.300), (0.127, 0.360), (0.097, 0.420), (0.071, 0.455), (0.062, 0.472)], 'skirt', segs=88, sy=0.86, radial=pleat)
def frill(a, j):
    return 1 + 0.030 * sin(a * 15) * (1 - j / 2.0)
lathe(mb, [(0.160, 0.264), (0.157, 0.280), (0.150, 0.298)], 'white', segs=60, sy=0.86, radial=frill, zfn=lambda a, j: 0.006 * sin(a * 15) * (1 - j / 2.0))
skirt = mb.build(); parts.append((skirt, ('skirt',)))

mb = MB('Belt')
lathe(mb, [(0.066, 0.452), (0.069, 0.456), (0.069, 0.474), (0.066, 0.478)], 'belt', segs=28, sy=0.80)
belt = mb.build(); parts.append((belt, ('bone', 'hips')))
mb = MB('Charms')
heart(mb, (0, -0.058, 0.464), 0.015, 'gold', thickness=0.006)
# heart key-chain hanging from the belt
tube(mb, [Vector((0.030, -0.056, 0.455)), Vector((0.040, -0.080, 0.410)), Vector((0.046, -0.098, 0.372))], lambda u: 0.0022, lambda u: 0.0022, 'gold', segs=6, samples=5)
heart(mb, (0.046, -0.101, 0.356), 0.017, 'ribbon', thickness=0.006, rot_z=radians(-8))
charms = mb.build(); parts.append((charms, ('bone', 'hips')))

# legs
for s, tag in ((1, 'L'), (-1, 'R')):
    mb = MB(f'Leg{tag}')
    tube(mb, [Vector((s * 0.046, 0, 0.405)), Vector((s * 0.048, 0, 0.33)), Vector((s * 0.050, 0, 0.245))],
         lambda u: interp([(0, 0.044), (1, 0.037)], u), lambda u: interp([(0, 0.044), (1, 0.037)], u), 'skin', segs=16, samples=4, up=Vector((0, 1, 0)))
    tube(mb, [Vector((s * 0.050, 0, 0.275)), Vector((s * 0.051, 0, 0.20)), Vector((s * 0.052, 0, 0.10)), Vector((s * 0.052, 0, 0.045))],
         lambda u: interp([(0, 0.0385), (0.35, 0.036), (1, 0.027)], u), lambda u: interp([(0, 0.0385), (0.35, 0.036), (1, 0.027)], u), 'sock', segs=16, samples=6, up=Vector((0, 1, 0)))
    # sock frill
    lathe(mb, [(0.040, 0.268), (0.043, 0.276), (0.040, 0.286)], 'white', segs=36, radial=lambda a, j: 1 + 0.05 * sin(a * 12) * (1 - j / 2.0),
          offset=Vector((s * 0.050, 0, 0)))
    leg = mb.build(); parts.append((leg, ('auto', ['hips', f'thigh_{tag}', f'shin_{tag}', f'foot_{tag}'])))
    mb = MB(f'Shoe{tag}')
    ellipsoid(mb, (s * 0.052, -0.024, 0.031), (0.037, 0.064, 0.031), 'shoe', nu=20, nv=12, flat_z=0.006)
    ellipsoid(mb, (s * 0.052, -0.024, 0.010), (0.040, 0.068, 0.012), 'sole', nu=20, nv=8, flat_z=0.0)
    tube(mb, [Vector((s * 0.052 - 0.034, -0.004, 0.040)), Vector((s * 0.052, -0.008, 0.060)), Vector((s * 0.052 + 0.034, -0.004, 0.040))], lambda u: 0.0045, lambda u: 0.0030, 'shoe', segs=8, samples=6, up=Vector((0, 0, 1)))
    bow(mb, (s * 0.052, -0.058, 0.052), 0.020, 'ribbon', tails=False)
    shoe = mb.build(); parts.append((shoe, ('bone', f'foot_{tag}')))

# garter with heart (left leg)
mb = MB('Garter')
lathe(mb, [(0.0405, 0.312), (0.0425, 0.316), (0.0425, 0.328), (0.0405, 0.332)], 'belt', segs=24, offset=Vector((0.049, 0, 0)))
garter = mb.build(); parts.append((garter, ('bone', 'thigh_L')))
mb = MB('GarterCharm'); heart(mb, (0.049, -0.044, 0.322), 0.011, 'ribbon', thickness=0.005)
gc = mb.build(); parts.append((gc, ('bone', 'thigh_L')))

# collar, neck ribbon, choker, buttons
mb = MB('Details')
for s in (1, -1):
    tri = [Vector((s * 0.004, -0.070, 0.627)), Vector((s * 0.052, -0.056, 0.642)), Vector((s * 0.036, -0.074, 0.588))]
    mb.add(tri, orient(tri, [(0, 1, 2)]), 'blouse')
bow(mb, (0, -0.078, 0.596), 0.026, 'skirt', tails=True)
for z in (0.560, 0.520, 0.480):
    r = 0.078 if z > 0.54 else (0.070 if z > 0.50 else 0.061)
    ellipsoid(mb, (0, -r * 0.78 - 0.001, z), (0.0055, 0.004, 0.0055), 'skirt', nu=10, nv=6)
details = mb.build(); parts.append((details, ('auto', ['spine', 'chest', 'neck'])))
mb = MB('Choker')
lathe(mb, [(0.0318, 0.660), (0.0325, 0.664), (0.0325, 0.672), (0.0318, 0.676)], 'belt', segs=20)
heart(mb, (0, -0.034, 0.667), 0.0085, 'ribbon', thickness=0.004)
choker = mb.build(); parts.append((choker, ('bone', 'neck')))

# ----------------------------------------------------------------------------- proportions
# The head group is authored at a large "chibi" size and then scaled about the top of the neck.
# Long hair keeps its original width and length below the shoulders so it never cuts into the arms.
HEAD_SCALE = float(os.environ.get('MIYU_HEAD_SCALE', '0.62'))
PIVOT = Vector((0, 0, 0.68))
def _smooth01(t):
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)
def head_xf(p, long_hair=False):
    p = Vector(p)
    if not long_hair:
        return PIVOT + (p - PIVOT) * HEAD_SCALE
    w = _smooth01((p.z - 0.60) / 0.15)
    k = 1 + (HEAD_SCALE - 1) * w
    return Vector((p.x * k, p.y * k, p.z + (HEAD_SCALE - 1) * (p.z - PIVOT.z) * w))
HEAD_PARTS = {'Head', 'Eyes', 'Brows', 'Mouth', 'Face', 'Hair', 'HairBack', 'Bangs', 'SideLocks', 'Ears', 'HairRibbons'}
LONG_HAIR = {'HairBack', 'SideLocks'}
for ob, spec in parts:
    if ob.name in HEAD_PARTS:
        long_hair = ob.name in LONG_HAIR
        for v in ob.data.vertices:
            v.co = head_xf(v.co, long_hair)
        if ob.data.shape_keys:
            for kb in ob.data.shape_keys.key_blocks:
                for pt in kb.data:
                    pt.co = head_xf(pt.co, long_hair)
        ob.data.update()

# ----------------------------------------------------------------------------- armature
arm = bpy.data.armatures.new('MiyuRig'); rig = bpy.data.objects.new('MiyuRig', arm)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
def bone(name, head_, tail_, parent=None, deform=True):
    b = arm.edit_bones.new(name); b.head = Vector(head_); b.tail = Vector(tail_)
    if parent: b.parent = arm.edit_bones[parent]
    b.use_connect = False; b.use_deform = deform
    return b
bone('root', (0, 0, 0), (0, 0, 0.10), None, deform=False)
bone('hips', (0, 0, 0.40), (0, 0, 0.46), 'root')
bone('spine', (0, 0, 0.46), (0, 0, 0.53), 'hips')
bone('chest', (0, 0, 0.53), (0, 0, 0.62), 'spine')
bone('neck', (0, 0, 0.62), (0, 0, 0.69), 'chest')
bone('head', (0, 0, 0.69), head_xf((0, 0, 0.90)), 'neck')
for s, tag in ((1, 'L'), (-1, 'R')):
    bone(f'ear_{tag}', head_xf((s * 0.074, 0.018, 0.968)), head_xf((s * 0.132, 0.002, 1.070)), 'head')
    bone(f'shoulder_{tag}', (s * 0.030, 0, 0.600), (s * 0.085, 0, 0.585), 'chest')
    bone(f'upperarm_{tag}', (s * 0.085, 0, 0.585), (s * 0.137, 0, 0.467), f'shoulder_{tag}')
    bone(f'forearm_{tag}', (s * 0.137, 0, 0.467), (s * 0.173, -0.010, 0.362), f'upperarm_{tag}')
    bone(f'hand_{tag}', (s * 0.173, -0.010, 0.362), (s * 0.188, -0.014, 0.305), f'forearm_{tag}')
    bone(f'thigh_{tag}', (s * 0.046, 0, 0.385), (s * 0.050, 0, 0.20), 'hips')
    bone(f'shin_{tag}', (s * 0.050, 0, 0.20), (s * 0.052, 0, 0.045), f'thigh_{tag}')
    bone(f'foot_{tag}', (s * 0.052, 0, 0.045), (s * 0.052, -0.075, 0.012), f'shin_{tag}')
for name, parent, pts in chains:
    prev = parent
    long_hair = name.startswith('spring_back') or name.startswith('spring_side')
    pts = [head_xf(p, long_hair) for p in pts]
    for k in range(len(pts) - 1):
        b = bone(f'{name}_{k + 1}', pts[k], pts[k + 1], prev); prev = b.name
bpy.ops.object.mode_set(mode='OBJECT')

BONES = {b.name: (b.head_local.copy(), b.tail_local.copy()) for b in arm.bones}
REST = {b.name: b.matrix_local.to_3x3() for b in arm.bones}

def seg_dist(p, a, b):
    ab = b - a; t = max(0.0, min(1.0, (p - a).dot(ab) / max(1e-12, ab.length_squared)))
    return (p - (a + ab * t)).length

def smooth(t): t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)

def set_weights(ob, spec):
    me = ob.data
    groups = {}
    def add(i, name, w):
        if w <= 0.002: return
        if name not in groups: groups[name] = ob.vertex_groups.new(name=name)
        groups[name].add([i], w, 'REPLACE')
    kind = spec[0]
    for v in me.vertices:
        p = v.co; ws = {}
        if kind == 'bone':
            ws[spec[1]] = 1.0
        elif kind == 'ears':
            ws['ear_L' if p.x > 0 else 'ear_R'] = 1.0
        elif kind == 'zblend':
            table = spec[1]
            if p.z <= table[0][0]: ws[table[0][1]] = 1.0
            elif p.z >= table[-1][0]: ws[table[-1][1]] = 1.0
            else:
                for (z0, b0), (z1, b1) in zip(table, table[1:]):
                    if z0 <= p.z <= z1:
                        t = smooth((p.z - z0) / (z1 - z0)); ws[b0] = 1 - t; ws[b1] = t
        elif kind == 'auto':
            d = {bn: seg_dist(p, *BONES[bn]) for bn in spec[1]}
            top = sorted(d.items(), key=lambda kv: kv[1])[:3]
            tot = sum(1.0 / (dist + 0.004) ** 5 for _, dist in top)
            for bn, dist in top: ws[bn] = (1.0 / (dist + 0.004) ** 5) / tot
            # tighten: drop negligible weights
            s = sum(w for w in ws.values()); ws = {k: w / s for k, w in ws.items()}
        elif kind == 'torso':
            table = [(0.42, 'hips'), (0.50, 'spine'), (0.57, 'chest')]
            if p.z <= table[0][0]: ws['hips'] = 1.0
            elif p.z >= table[-1][0]: ws['chest'] = 1.0
            else:
                for (z0, b0), (z1, b1) in zip(table, table[1:]):
                    if z0 <= p.z <= z1:
                        t = smooth((p.z - z0) / (z1 - z0)); ws[b0] = 1 - t; ws[b1] = t
            if spec[1] and p.z > 0.555 and abs(p.x) > 0.045:
                k = smooth((abs(p.x) - 0.045) / 0.04) * smooth((p.z - 0.555) / 0.03) * 0.6
                ws = {bn: w * (1 - k) for bn, w in ws.items()}
                ws['shoulder_L' if p.x > 0 else 'shoulder_R'] = k
        elif kind == 'skirt':
            k = smooth((0.44 - p.z) / 0.14) * 0.35
            if k <= 0: ws['hips'] = 1.0
            else:
                l = smooth((p.x + 0.03) / 0.06)       # 0 at right (-X) .. 1 at left (+X)
                ws['hips'] = 1 - k; ws['thigh_L'] = k * l; ws['thigh_R'] = k * (1 - l)
        for bn, w in ws.items(): add(v.index, bn, w)

# chain weights use the per-vertex path parameter written by the tube builder (chain_i, chain_t)
def chain_weights(ob, head_bone, start, nb, names):
    me = ob.data
    tvals = [d.value for d in me.attributes['chain_t'].data]
    ivals = [int(round(d.value)) for d in me.attributes['chain_i'].data]
    groups = {}
    def add(i, bn, w):
        if w <= 0.002: return
        if bn not in groups: groups[bn] = ob.vertex_groups.new(name=bn)
        groups[bn].add([i], w, 'REPLACE')
    for v in me.vertices:
        t = tvals[v.index]; u = t - start
        bones = [f'{names[ivals[v.index]]}_{k + 1}' for k in range(nb)]
        if u <= 0: add(v.index, head_bone, 1.0); continue
        if u >= nb: add(v.index, bones[-1], 1.0); continue
        k = int(u); f = u - k
        w = 0.5 + 0.5 * sin(pi * f)
        if f < 0.5:
            add(v.index, bones[k], w)
            add(v.index, head_bone if k == 0 else bones[k - 1], 1 - w)
        else:
            if k + 1 < nb:
                add(v.index, bones[k], w); add(v.index, bones[k + 1], 1 - w)
            else:
                add(v.index, bones[k], 1.0)

def bind(ob, spec):
    kind = spec[0]
    if kind == 'chain':
        chain_weights(ob, spec[1], spec[2], spec[3], spec[4])
    else:
        set_weights(ob, spec)
    mod = ob.modifiers.new('Armature', 'ARMATURE'); mod.object = rig
    ob.parent = rig

for ob, spec in parts:
    bind(ob, spec)

# ----------------------------------------------------------------------------- animation
def q_world(rx, ry, rz):
    return Euler((radians(rx), radians(ry), radians(rz)), 'XYZ').to_quaternion()

def local_quat(bone_name, rx, ry, rz):
    R = REST[bone_name]
    qw = q_world(rx, ry, rz)
    return (R.inverted() @ qw.to_matrix() @ R).to_quaternion()

def local_vec(bone_name, d):
    return REST[bone_name].inverted() @ Vector(d)

def mirror(r): return (r[0], -r[1], -r[2])

def zero_pose(): return {}

def blend(a, b, t):
    out = {}
    for k in set(a) | set(b):
        ra = a.get(k, (0, 0, 0)); rb = b.get(k, (0, 0, 0))
        out[k] = tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3))
    return out

def env(t, a, b, fade=0.35):
    """1 inside [a,b] with smooth fades, 0 outside"""
    return smooth((t - a) / fade) * smooth((b - t) / fade)

def clip_idle(t):
    w = 2 * pi / 4.0
    return {
        'hips': (0, 1.0 * sin(w * t), 0.6 * sin(w * t)),
        'spine': (0.6 * sin(w * t - 0.5), -0.5 * sin(w * t), 0),
        'chest': (1.3 * sin(w * t), -0.5 * sin(w * t), 0),
        'head': (0.9 * sin(w * t * 2 + 0.4), -1.6 * sin(w * t), 1.2 * sin(w * t + 1.0)),
        'upperarm_L': (0, -2.0 + 1.2 * sin(w * t + 0.3), 0), 'upperarm_R': (0, 2.0 - 1.2 * sin(w * t + 0.3), 0),
        'forearm_L': (-3 + 1.5 * sin(w * t), 0, 0), 'forearm_R': (-3 + 1.5 * sin(w * t), 0, 0),
        'ear_L': (0, 0, 9 * exp(-((t - 2.7) / 0.07) ** 2)), 'ear_R': (0, 0, -9 * exp(-((t - 3.3) / 0.07) ** 2)),
    }, {'hips': (0, 0, -0.0025 * (1 - cos(w * t * 2)))}

def clip_hello(t):
    e = env(t, 0.0, 2.9, 0.4)
    wave = sin(2 * pi * 2.6 * (t - 0.5))
    return {
        'shoulder_R': (0, 14 * e, 0),
        'upperarm_R': (0, 62 * e + 5 * e * wave, 0),
        'forearm_R': (-8 * e, 58 * e + 26 * e * wave, 0),
        'hand_R': (0, 12 * e * wave, 0),
        'upperarm_L': (0, -3 * e, 0), 'forearm_L': (-6 * e, 0, 0),
        'head': (-2 * e, -7 * e + 1.5 * e * wave, -4 * e),
        'chest': (-2 * e, 2 * e, -3 * e), 'spine': (0, 1.5 * e, 0),
        'hips': (0, -1.5 * e, 0),
    }, {'hips': (0, 0, -0.006 * e * abs(sin(2 * pi * 1.3 * t)))}

def clip_pat(t):
    e = env(t, 0.0, 2.5, 0.35)
    rub = sin(2 * pi * 1.15 * t)
    return {
        'head': (9 * e, 4.5 * e * rub, 2 * e * rub),
        'neck': (3 * e, 0, 0), 'chest': (3 * e, 1.2 * e * rub, 0), 'spine': (1.5 * e, 0, 0),
        'shoulder_L': (0, -4 * e, 0), 'shoulder_R': (0, 4 * e, 0),
        'upperarm_L': (3 * e, -2 * e, 0), 'upperarm_R': (3 * e, 2 * e, 0),
        'forearm_L': (-8 * e, 0, 0), 'forearm_R': (-8 * e, 0, 0),
        'hips': (0, 1.2 * e * rub, 0),
    }, {'hips': (0, 0, -0.006 * e)}

def clip_cheer(t):
    e = env(t, 0.0, 2.9, 0.3)
    jump = abs(sin(2 * pi * 1.6 * t))
    return {
        'shoulder_L': (0, -22 * e, 0), 'shoulder_R': (0, 22 * e, 0),
        'upperarm_L': (0, -96 * e - 6 * e * jump, 0), 'upperarm_R': (0, 96 * e + 6 * e * jump, 0),
        'forearm_L': (0, -18 * e, 0), 'forearm_R': (0, 18 * e, 0),
        'head': (-7 * e, 2 * e * sin(2 * pi * 1.6 * t), 0),
        'chest': (-5 * e, 0, 0), 'spine': (-2 * e, 0, 0),
        'thigh_L': (-10 * e * (1 - jump), 0, 0), 'thigh_R': (-10 * e * (1 - jump), 0, 0),
        'shin_L': (16 * e * (1 - jump), 0, 0), 'shin_R': (16 * e * (1 - jump), 0, 0),
    }, {'hips': (0, 0, 0.022 * e * jump - 0.012 * e)}

def clip_dance(t):
    s = sin(2 * pi * t / 1.0); c = cos(2 * pi * t / 1.0); b = abs(sin(2 * pi * t / 0.5))
    return {
        'hips': (0, 7 * s, 9 * s), 'spine': (2, -4 * s, -5 * s), 'chest': (2, -5 * s, -6 * s),
        'head': (-2 + 3 * b, 7 * sin(2 * pi * t / 1.0 + 0.5), 6 * s),
        'upperarm_L': (-22 * c, -38 - 22 * s, 0), 'upperarm_R': (22 * c, 38 - 22 * s, 0),
        'forearm_L': (-55 - 22 * s, 0, 0), 'forearm_R': (-55 + 22 * s, 0, 0),
        'thigh_L': (-16 * max(0, s), 4 * s, 0), 'thigh_R': (-16 * max(0, -s), 4 * s, 0),
        'shin_L': (26 * max(0, s), 0, 0), 'shin_R': (26 * max(0, -s), 0, 0),
        'foot_L': (-8 * max(0, s), 0, 0), 'foot_R': (-8 * max(0, -s), 0, 0),
    }, {'hips': (0, 0, -0.014 * b)}

def clip_rest(t):
    w = 2 * pi / 6.0
    return {
        'chest': (2.6 * sin(w * t), 0, 0), 'spine': (1.2 * sin(w * t - 0.4), 0, 0),
        'head': (6 + 1.2 * sin(w * t), 1.5 * sin(w * t * 0.5), 0),
        'upperarm_L': (0, -1.5, 0), 'upperarm_R': (0, 1.5, 0),
        'hips': (0, 0.8 * sin(w * t * 0.5), 0),
    }, {'hips': (0, 0, -0.003 * (1 - sin(w * t)))}

def clip_talk(t):
    return {
        'head': (2.5 * sin(2 * pi * t / 1.2) + 1.4 * sin(2 * pi * t / 0.6), 1.8 * sin(2 * pi * t / 2.4 + 0.6), 3.2 * sin(2 * pi * t / 2.4)),
        'chest': (0.8 * sin(2 * pi * t / 1.2), 0, 1.6 * sin(2 * pi * t / 2.4)),
        'upperarm_R': (-14 + 3 * sin(2 * pi * t / 1.2), 4, 0), 'forearm_R': (-42 + 10 * sin(2 * pi * t / 1.2), 0, 0),
        'upperarm_L': (0, -2, 0), 'forearm_L': (-8, 0, 0),
        'hips': (0, 0.8 * sin(2 * pi * t / 2.4), 0),
    }, {}

def clip_hold(t):
    e = 1.0
    bob = sin(2 * pi * t / 1.0)
    return {
        'upperarm_L': (-38, 16, 0), 'upperarm_R': (-38, -16, 0),
        'forearm_L': (-62 + 4 * bob, 24, 0), 'forearm_R': (-62 + 4 * bob, -24, 0),
        'hand_L': (0, 20, 0), 'hand_R': (0, -20, 0),
        'head': (9 + 1.5 * bob, 2 * sin(2 * pi * t / 2.0), 0), 'chest': (3, 0, 0),
        'hips': (0, 1.2 * sin(2 * pi * t / 2.0), 0),
    }, {'hips': (0, 0, -0.004 * (1 + bob))}

def clip_sad(t):
    e = smooth(t / 0.8)
    s = sin(2 * pi * t / 3.0)
    return {
        'head': (19 * e + 1.5 * s * e, -4 * e, 0), 'neck': (6 * e, 0, 0),
        'chest': (7 * e, 0, 0), 'spine': (4 * e, 0, 0),
        'upperarm_L': (5 * e, -1 * e, 0), 'upperarm_R': (5 * e, 1 * e, 0),
        'forearm_L': (-6 * e, 0, 0), 'forearm_R': (-6 * e, 0, 0),
        'hips': (0, 0.6 * s * e, 0),
    }, {'hips': (0, 0, -0.012 * e)}

def clip_sleep(t):
    w = 2 * pi / 8.0
    return {
        'head': (20 + 2.2 * sin(w * t), 9 + 1.0 * sin(w * t * 0.5), 0), 'neck': (8, 0, 0),
        'chest': (6 + 2.8 * sin(w * t), 0, 0), 'spine': (3 + 1.2 * sin(w * t - 0.5), 0, 0),
        'upperarm_L': (2, -1, 0), 'upperarm_R': (2, 1, 0),
        'forearm_L': (-5, 0, 0), 'forearm_R': (-5, 0, 0),
        'hips': (0, 1.0 * sin(w * t * 0.5), 0),
    }, {'hips': (0, 0, -0.010 - 0.003 * sin(w * t))}

def clip_think(t):
    s = sin(2 * pi * t / 3.0)
    return {
        'upperarm_R': (-46, -18, 0), 'forearm_R': (-118 + 3 * s, -30, 0), 'hand_R': (0, -10, 0),
        'upperarm_L': (0, -3, 0), 'forearm_L': (-12, 0, 0),
        'head': (3 + 1.5 * s, -9 + 1.5 * s, 7), 'chest': (1, 0, 2),
        'hips': (0, 1.0 * s, 0),
    }, {}

def clip_surprise(t):
    e = env(t, 0.0, 1.3, 0.16)
    return {
        'chest': (-9 * e, 0, 0), 'spine': (-4 * e, 0, 0), 'head': (-7 * e, 0, 0),
        'upperarm_L': (0, -28 * e, 0), 'upperarm_R': (0, 28 * e, 0),
        'forearm_L': (-48 * e, 0, 0), 'forearm_R': (-48 * e, 0, 0),
    }, {'hips': (0, 0, 0.012 * e)}

def clip_focus(t):
    w = 2 * pi / 6.0
    return {
        'head': (11 + 1.0 * sin(w * t), 2.0 * sin(w * t * 0.5), 1.5 * sin(w * t)),
        'chest': (4 + 1.2 * sin(w * t), 0, 0), 'spine': (2, 0, 0),
        'upperarm_L': (6, -2, 0), 'upperarm_R': (6, 2, 0),
        'forearm_L': (-28, 14, 0), 'forearm_R': (-28, -14, 0),
        'hips': (0, 0.8 * sin(w * t * 0.5), 0),
    }, {'hips': (0, 0, -0.004)}

CLIPS = [
    ('Idle', 4.0, True, clip_idle), ('Hello', 3.0, False, clip_hello), ('Pat', 2.6, False, clip_pat),
    ('Cheer', 3.0, False, clip_cheer), ('Dance', 4.0, True, clip_dance), ('Rest', 6.0, True, clip_rest),
    ('Talk', 2.4, True, clip_talk), ('Hold', 3.0, True, clip_hold), ('Sad', 3.0, False, clip_sad),
    ('Sleep', 8.0, True, clip_sleep), ('Think', 3.0, True, clip_think), ('Surprise', 1.4, False, clip_surprise),
    ('Focus', 6.0, True, clip_focus),
]

rig.animation_data_create()
actions = []
for name, dur, loop, fn in CLIPS:
    act = bpy.data.actions.new(name); rig.animation_data.action = act
    frames = int(round(dur * FPS))
    touched = set()
    for f in range(frames + 1):
        t = f / FPS
        rots, locs = fn(t)
        for bn, r in rots.items():
            pb = rig.pose.bones[bn]; pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = local_quat(bn, *r)
            pb.keyframe_insert('rotation_quaternion', frame=f)
            touched.add(bn)
        for bn, d in locs.items():
            pb = rig.pose.bones[bn]
            pb.location = local_vec(bn, d)
            pb.keyframe_insert('location', frame=f)
            touched.add(bn)
    actions.append((name, act, frames))

# one NLA track per clip so the glTF exporter writes each as its own animation
ad = rig.animation_data
ad.action = None
for pb in rig.pose.bones:
    pb.rotation_quaternion = (1, 0, 0, 0); pb.location = (0, 0, 0)
for name, act, frames in actions:
    tr = ad.nla_tracks.new(); tr.name = name
    st = tr.strips.new(name, 0, act); st.name = name
    try:
        if hasattr(st, 'action_slot') and act.slots: st.action_slot = act.slots[0]
    except Exception as e:
        print('slot assign:', e)

# ----------------------------------------------------------------------------- export
os.makedirs(ASSETS, exist_ok=True)
out = os.path.join(ASSETS, 'miyu.glb')
props = bpy.ops.export_scene.gltf.get_rna_type().properties.keys()
want = dict(filepath=out, export_format='GLB', use_selection=False, export_apply=False, export_yup=True,
            export_animations=True, export_animation_mode='NLA_TRACKS', export_nla_strips=True, export_skins=True,
            export_morph=True, export_morph_normal=False, export_vertex_color='ACTIVE', export_all_vertex_colors=False,
            export_active_vertex_color_when_no_material=True, export_materials='EXPORT', export_optimize_animation_size=True,
            export_force_sampling=True, export_frame_range=False, export_def_bones=False, export_reset_pose_bones=True,
            export_tangents=False, export_normals=True, export_texcoords=False, export_cameras=False, export_lights=False,
            export_extras=False, export_anim_single_armature=True, export_bake_animation=False, export_current_frame=False,
            export_image_format='NONE', export_morph_animation=False, export_rest_position_armature=True)
bpy.ops.export_scene.gltf(**{k: v for k, v in want.items() if k in props})
print('EXPORTED', out, round(os.path.getsize(out) / 1e6, 2), 'MB')

# ----------------------------------------------------------------------------- preview renders
if PREVIEW:
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'; scene.cycles.samples = int(os.environ.get('MIYU_SAMPLES', '40'))
    scene.cycles.use_denoising = True
    scene.render.film_transparent = False
    world = bpy.data.worlds.new('W'); scene.world = world; world.use_nodes = True
    world.node_tree.nodes['Background'].inputs[0].default_value = (0.86, 0.80, 0.80, 1)
    world.node_tree.nodes['Background'].inputs[1].default_value = 0.9
    sun = bpy.data.objects.new('Sun', bpy.data.lights.new('Sun', 'SUN')); scene.collection.objects.link(sun)
    sun.data.energy = 2.6; sun.data.angle = radians(18); sun.rotation_euler = (radians(58), 0, radians(-28))
    cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); scene.collection.objects.link(cam); scene.camera = cam
    cam.data.lens = 85
    def look(pos, target):
        cam.location = Vector(pos)
        d = Vector(target) - cam.location
        cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    hz = PIVOT.z + (0.84 - 0.69) * HEAD_SCALE
    views = {'front': ((0, -3.0, 0.56), (0, 0, 0.50), 600, 800), 'face': ((0.0, -1.25 * HEAD_SCALE, hz + 0.03), (0, 0, hz), 700, 700),
             'three': ((1.6, -2.5, 0.70), (0, 0, 0.50), 600, 800), 'side': ((3.0, 0.0, 0.56), (0, 0, 0.50), 600, 800)}
    only = os.environ.get('MIYU_VIEWS')
    for name, (pos, tgt, w, h) in views.items():
        if only and name not in only.split(','): continue
        look(pos, tgt); scene.render.resolution_x = w; scene.render.resolution_y = h
        scene.render.filepath = os.path.join(PREVIEW_DIR, f'{name}.png')
        bpy.ops.render.render(write_still=True)
        print('RENDERED', scene.render.filepath)
