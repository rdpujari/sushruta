"""Pack the public Hospital Controller visual meshes into the one glTF binary that the site's optional 3D view loads.
Source meshes: hospital_description/meshes/visual of https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER at
commit bf678d5 (GPL-3.0-or-later, copyright 2026 Siemens Healthineers AG). The output is GPL-3.0-or-later as well.
- parts: the URDF static parts at their home pose (room_static, hospital_bed, CT parts); doors, trolley, ceiling left out
- frame: world, z up, metres (the files' own frame; every placed part has a zero origin in the URDF)
- one primitive per material (fewer draw calls); vertices welded after quantization
- KHR_mesh_quantization (no decoder, no wasm): positions int16 normalized with a node scale (step 0.25 mm over 16 m),
  normals int8 normalized (authored normals kept), UVs uint16 normalized; the bed texture stays an external PNG
  (the site's content security policy has no blob:)
Geometry is not simplified; triangles that collapse to zero area after quantization are dropped and counted.
usage: python pack_public.py MESH_VISUAL_DIR OUT_DIR"""
import json, os, struct, sys, shutil
import numpy as np

CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def load(path):
    if path.lower().endswith(".glb"):
        with open(path, "rb") as f:
            f.read(12); n, _ = struct.unpack("<I4s", f.read(8)); return json.loads(f.read(n))
    return json.load(open(path, encoding="utf-8"))


def mat(node):
    if "matrix" in node: return np.array(node["matrix"], float).reshape(4, 4).T
    t = np.array(node.get("translation", [0, 0, 0]), float); q = node.get("rotation", [0, 0, 0, 1]); s = np.array(node.get("scale", [1, 1, 1]), float)
    x, y, z, w = q
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4); M[:3, :3] = R * s; M[:3, 3] = t; return M


def buffers(path, j):
    if path.lower().endswith(".glb"):
        b = open(path, "rb").read(); n = struct.unpack("<I", b[12:16])[0]; off = 20 + n
        return [b[off + 8: off + 8 + struct.unpack("<I", b[off:off + 4])[0]]]
    return [open(os.path.join(os.path.dirname(path), x["uri"]), "rb").read() for x in j["buffers"]]


def acc(j, bufs, i):
    a = j["accessors"][i]; v = j["bufferViews"][a["bufferView"]]; k = NC[a["type"]]; dt = np.dtype(CT[a["componentType"]]).newbyteorder("<")
    start = v.get("byteOffset", 0) + a.get("byteOffset", 0); stride = v.get("byteStride", 0) or dt.itemsize * k
    buf = bufs[v.get("buffer", 0)]
    rows = np.frombuffer(buf, np.uint8, count=stride * a["count"] if start + stride * a["count"] <= len(buf) else len(buf) - start, offset=start)
    rows = np.resize(rows, stride * a["count"]).reshape(a["count"], stride)[:, :dt.itemsize * k]
    return np.ascontiguousarray(rows).view(dt).reshape(a["count"], k).astype(float)


SRC = sys.argv[1] if len(sys.argv) > 2 else ""
PARTS = ["room_static", "hospital_bed", "ct_base", "ct_gantry", "ct_carriage_base", "ct_cantilever_support",
         "ct_shroud_01", "ct_shroud_02", "ct_shroud_03", "ct_shroud_04", "ct_shroud_05", "ct_tabletop"]


def gather():
    groups = {}   # material key -> lists
    for part in PARTS:
        path = os.path.join(SRC, part + ".gltf"); j = load(path); bufs = buffers(path, j)
        def walk(i, P):
            n = j["nodes"][i]; W = P @ mat(n)
            if "mesh" in n:
                for pr in j["meshes"][n["mesh"]]["primitives"]:
                    m = j["materials"][pr["material"]] if "material" in pr else {"name": "default"}
                    pbr = m.get("pbrMetallicRoughness", {}); tex = "baseColorTexture" in pbr
                    key = json.dumps({"name": m.get("name"), "pbr": {k: v for k, v in pbr.items() if k != "baseColorTexture"},
                                      "tex": j["images"][j["textures"][pbr["baseColorTexture"]["index"]]["source"]]["uri"] if tex else None,
                                      "ds": m.get("doubleSided", False)}, sort_keys=True)
                    X = acc(j, bufs, pr["attributes"]["POSITION"]); X = (np.c_[X, np.ones(len(X))] @ W.T)[:, :3]
                    N = acc(j, bufs, pr["attributes"]["NORMAL"]) @ np.linalg.inv(W[:3, :3]) if "NORMAL" in pr["attributes"] else np.zeros_like(X)
                    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
                    U = acc(j, bufs, pr["attributes"]["TEXCOORD_0"]) if tex else None
                    I = acc(j, bufs, pr["indices"]).astype(np.int64).ravel() if "indices" in pr else np.arange(len(X))
                    g = groups.setdefault(key, {"X": [], "N": [], "U": [], "I": [], "n": 0})
                    g["X"].append(X); g["N"].append(N); g["U"].append(U); g["I"].append(I + g["n"]); g["n"] += len(X)
            for c in n.get("children", []): walk(c, W)
        for r in j["scenes"][j.get("scene", 0)]["nodes"]: walk(r, np.eye(4))
    return groups


def chunks(T, cap=65535):
    """Split triangles (n,3) into runs that each use at most cap distinct vertices."""
    out, start, seen = [], 0, set()
    for k, t in enumerate(T.tolist()):
        new = {v for v in t if v not in seen}
        if len(seen) + len(new) > cap: out.append(T[start:k]); start, seen = k, set(); new = set(t)
        seen |= new
    out.append(T[start:]); return out


def main(out):
    os.makedirs(out, exist_ok=True); groups = gather()
    allX = np.vstack([np.vstack(g["X"]) for g in groups.values()]); lo, hi = allX.min(0), allX.max(0)
    ctr, half = (lo + hi) / 2, (hi - lo) / 2
    bin_ = bytearray(); views, accs, meshes_prims, mats, images, textures = [], [], [], [], [], []
    def add(arr, target, comp, typ, normalized=False, stride=None, minmax=False):
        while len(bin_) % 4: bin_.append(0)
        off = len(bin_); raw = arr.tobytes(); bin_.extend(raw)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
        if target: v["target"] = target
        if stride: v["byteStride"] = stride
        views.append(v); a = {"bufferView": len(views) - 1, "componentType": comp, "count": int(arr.shape[0]), "type": typ}
        if normalized: a["normalized"] = True
        if minmax: a["min"] = arr.min(0).astype(int).tolist(); a["max"] = arr.max(0).astype(int).tolist()
        accs.append(a); return len(accs) - 1
    tri_in = tri_out = 0; v_in = v_out = 0; v_split = [0]
    for key, g in groups.items():
        K = json.loads(key); X = np.vstack(g["X"]); N = np.vstack(g["N"]); I = np.concatenate(g["I"])
        qX = np.round((X - ctr) / half * 32767).astype(np.int16)
        qN = np.round(N * 127).astype(np.int8)
        flat = FLAT and not K["tex"]                          # --flat: no stored normals for untextured materials (shading changes)
        cols = [qX.view(np.uint8).reshape(len(X), -1)] + ([] if flat else [qN.view(np.uint8).reshape(len(X), -1)])
        if K["tex"]:
            U = np.vstack(g["U"]); qU = np.round(np.clip(U, 0, 1) * 65535).astype(np.uint16); cols.append(qU.view(np.uint8).reshape(len(X), -1))
        rows = np.ascontiguousarray(np.hstack(cols)); uniq, inv = np.unique(rows.view(np.dtype((np.void, rows.shape[1]))).ravel(), return_inverse=True)
        first = np.zeros(len(uniq), np.int64); first[inv[::-1]] = np.arange(len(X))[::-1]
        I2 = inv[I].reshape(-1, 3); tri_in += len(I2); v_in += len(X)
        keep = (I2[:, 0] != I2[:, 1]) & (I2[:, 1] != I2[:, 2]) & (I2[:, 0] != I2[:, 2]); I2 = I2[keep]; tri_out += len(I2); v_out += len(uniq)
        mat_ = {"name": K["name"], "pbrMetallicRoughness": dict(K["pbr"]), "doubleSided": K["ds"]}
        if K["tex"]:
            shutil.copy(os.path.join(SRC, K["tex"]), os.path.join(out, K["tex"]))
            images.append({"uri": K["tex"]}); textures.append({"source": len(images) - 1}); mat_["pbrMetallicRoughness"]["baseColorTexture"] = {"index": len(textures) - 1}
        mats.append(mat_)
        for C in chunks(I2):                         # each chunk under 65,536 vertices, so 16-bit indices
            used, local = np.unique(C, return_inverse=True); src = first[used]
            Xq, Nq = qX[src], qN[src]
            Np = np.zeros((len(src), 4), np.int8); Np[:, :3] = Nq
            Xp = np.zeros((len(src), 4), np.int16); Xp[:, :3] = Xq
            attrs = {"POSITION": add(Xp, 34962, 5122, "VEC3", True, 8)}
            if not flat: attrs["NORMAL"] = add(Np, 34962, 5120, "VEC3", True, 4)
            accs[attrs["POSITION"]]["min"] = Xq.min(0).astype(int).tolist(); accs[attrs["POSITION"]]["max"] = Xq.max(0).astype(int).tolist()
            if K["tex"]: attrs["TEXCOORD_0"] = add(qU[src], 34962, 5123, "VEC2", True)
            ia = add(local.astype(np.uint16).ravel(), 34963, 5123, "SCALAR")
            meshes_prims.append({"attributes": attrs, "indices": ia, "material": len(mats) - 1}); v_split[0] += len(src)
    while len(bin_) % 4: bin_.append(0)
    gl = {"asset": {"version": "2.0", "generator": "pack_public.py", "copyright": "2026 Siemens Healthineers AG, GPL-3.0-or-later (Hospital Controller bf678d5); packed by Sushruta"},
          "extensionsUsed": ["KHR_mesh_quantization"], "extensionsRequired": ["KHR_mesh_quantization"],
          "scene": 0, "scenes": [{"nodes": [0]}],
          "nodes": [{"name": "hospital_world_zup", "mesh": 0, "translation": ctr.tolist(), "scale": half.tolist()}],
          "meshes": [{"primitives": meshes_prims}], "materials": mats, "accessors": accs, "bufferViews": views,
          "buffers": [{"byteLength": len(bin_)}]}
    if images: gl["images"] = images; gl["textures"] = textures; gl["samplers"] = [{}]
    js = json.dumps(gl, separators=(",", ":")).encode(); js += b" " * (-len(js) % 4)
    glb = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(js) + 8 + len(bin_)) + struct.pack("<I4s", len(js), b"JSON") + js + struct.pack("<I4s", len(bin_), b"BIN\0") + bytes(bin_)
    open(os.path.join(out, "hospital.glb"), "wb").write(glb)
    print("primitives %d, vertices after chunking %d" % (len(meshes_prims), v_split[0])); print("materials %d, vertices %d -> %d, triangles %d -> %d (degenerate after welding dropped: %d), glb %.2f MB, max position error %.2f mm"
          % (len(mats), v_in, v_out, tri_in, tri_out, tri_in - tri_out, len(glb) / 1048576, (half / 32767).max() * 1000 / 2))


FLAT = False
if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit(__doc__)
    main(sys.argv[2])
