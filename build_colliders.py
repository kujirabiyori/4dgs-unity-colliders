#!/usr/bin/env python3
"""
コマごとの PLY (time_XXXXX.ply) から、体のコライダーを作る。

ガウスの中心を KMeans で部位に分け、部位ごとの凸包にする。
前のコマの中心を引き継ぐので、同じ番号の部位は全コマで同じ場所を指す。

出力 (--out-dir):
  meshes/frame_00000.obj ... : コマごと・部位ごとの凸包
  collider_meta.json         : fps・部位数・コマ数
"""

import argparse
import json
import os
import sys

import numpy as np

from fdgs_lang import tr

try:
    from plyfile import PlyData
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial import ConvexHull
    from sklearn.cluster import KMeans
except ImportError as e:
    sys.exit(tr(f"依存ライブラリの読み込みに失敗しました: {e}\n"
                f"  実行中の Python: {sys.executable}\n"
                f"  この Python に次を入れてください: pip install numpy plyfile scipy scikit-learn",
                f"Could not import the required packages: {e}\n"
                f"  Python in use: {sys.executable}\n"
                f"  Install them for this Python: pip install numpy plyfile scipy scikit-learn"))


def load_points(ply_path, opacity_threshold):
    """不透明度がしきい値を超えるガウスの中心 (N, 3) を返す。"""
    v = PlyData.read(ply_path)["vertex"]
    points = np.stack([v["x"], v["y"], v["z"]], 1).astype(np.float64)
    if "opacity" in v.data.dtype.names:
        opacity = 1.0 / (1.0 + np.exp(-np.asarray(v["opacity"], dtype=np.float64)))
        points = points[opacity > opacity_threshold]
    return points


def main_body(points, voxel):
    """voxel の格子で、となり合ってつながった一番大きいかたまり (人) だけを残す。"""
    if voxel <= 0 or len(points) == 0:
        return points
    keys = np.floor(points / voxel).astype(np.int64)
    uniq, inv = np.unique(keys, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    index = {tuple(k): i for i, k in enumerate(uniq)}
    parent = list(range(len(uniq)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    offsets = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) if (dx, dy, dz) > (0, 0, 0)]
    for i, k in enumerate(uniq):
        for d in offsets:
            j = index.get((k[0] + d[0], k[1] + d[1], k[2] + d[2]))
            if j is not None:
                ra, rb = find(i), find(j)
                if ra != rb:
                    parent[ra] = rb
    roots = np.array([find(i) for i in range(len(uniq))])
    best = np.argmax(np.bincount(roots[inv], minlength=len(uniq)))
    return points[roots[inv] == best]


def downsample(points, max_points):
    if len(points) <= max_points:
        return points
    return points[np.linspace(0, len(points) - 1, max_points).astype(int)]


def cluster_tracked(points, n_parts, prev_centers, seed=42):
    """部位に分け、番号を前のコマとそろえる。戻り値: 点ごとの部位番号, 部位の中心 (n_parts, 3)"""
    if prev_centers is None:
        km = KMeans(n_clusters=n_parts, init="k-means++", n_init=10, random_state=seed)
    else:
        km = KMeans(n_clusters=n_parts, init=prev_centers, n_init=1, random_state=seed)
    raw_labels = km.fit_predict(points)
    new_centers = km.cluster_centers_

    # order[部位番号] = KMeans のクラスタ番号
    if prev_centers is None:
        order = np.lexsort((new_centers[:, 2], new_centers[:, 1], new_centers[:, 0]))
    else:
        cost = np.linalg.norm(new_centers[:, None, :] - prev_centers[None, :, :], axis=2)
        row, col = linear_sum_assignment(cost)
        order = np.empty(n_parts, dtype=int)
        order[col] = row
    remap = np.empty(n_parts, dtype=int)
    remap[order] = np.arange(n_parts)
    return remap[raw_labels], new_centers[order]


def tiny_cube(center, half=0.03):
    """凸包を作れない部位の代わりに置く小さな立方体。部位の数を全コマでそろえるため。"""
    signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], dtype=np.float64)
    faces = [
        (1, 2, 4), (1, 4, 3), (5, 7, 8), (5, 8, 6),
        (1, 5, 6), (1, 6, 2), (3, 4, 8), (3, 8, 7),
        (1, 3, 7), (1, 7, 5), (2, 6, 8), (2, 8, 4),
    ]
    return center + signs * half, faces


def hull_of(points):
    """凸包の (頂点, 1 始まりの面) を返す。作れなければ None。"""
    if len(points) < 4:
        return None
    try:
        hull = ConvexHull(points)
    except Exception:   # 点が一直線・同じ平面にあるなど
        return None
    remap = {old: new for new, old in enumerate(hull.vertices)}
    faces = [(remap[a] + 1, remap[b] + 1, remap[c] + 1) for a, b, c in hull.simplices]
    return points[hull.vertices], faces


def build_parts(points, labels, centers):
    return [hull_of(points[labels == k]) or tiny_cube(centers[k]) for k in range(len(centers))]


def write_obj(path, parts):
    """部位ごとの (頂点, 面) を 1 つの OBJ に書く。
    Unity はマテリアルごとにサブメッシュを分けるので、部位ごとに別のマテリアルを割り当てる。"""
    mtl_path = os.path.splitext(path)[0] + ".mtl"
    with open(path, "w") as f:
        f.write(f"mtllib {os.path.basename(mtl_path)}\n")
        offset = 0
        for k, (verts, faces) in enumerate(parts):
            f.write(f"o Part_{k:02d}\nusemtl part_{k:02d}\n")
            for v in verts:
                f.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
            for a, b, c in faces:
                f.write(f"f {a + offset} {b + offset} {c + offset}\n")
            offset += len(verts)
    with open(mtl_path, "w") as f:
        for k in range(len(parts)):
            f.write(f"newmtl part_{k:02d}\nKd 0.8 0.8 0.8\n\n")


def main():
    ap = argparse.ArgumentParser(description=tr(__doc__, "Split each frame of a 3DGS sequence into body parts and write one convex hull per part (OBJ)."),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ply-dir", required=True, help=tr("time_XXXXX.ply のフォルダ", "folder of time_XXXXX.ply"))
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--num-parts", type=int, default=12, help=tr("1 コマあたりの部位の数", "number of body parts per frame"))
    ap.add_argument("--opacity-threshold", type=float, default=0.65, help=tr("この不透明度以下のガウスは使わない",
                                                                             "ignore Gaussians with this opacity or lower"))
    ap.add_argument("--fps", type=float, default=30.0, help=tr("再生 FPS (collider_meta.json に記録)",
                                                               "playback FPS (saved in collider_meta.json)"))
    ap.add_argument("--max-points", type=int, default=8000, help=tr("部位に分けるときに使う点の上限",
                                                                    "maximum number of points used for splitting into parts"))
    ap.add_argument("--main-body", type=float, default=0.0, metavar="VOXEL",
                    help=tr("この大きさの格子 (PLY の単位) でつながった一番大きいかたまり (人) だけ使う。0 = しない",
                            "use only the largest connected cluster (the person) on a grid of this size (PLY units). 0 = off"))
    args = ap.parse_args()

    files = sorted(f for f in os.listdir(args.ply_dir) if f.endswith(".ply"))
    if not files:
        sys.exit(tr(f".ply が見つかりません: {args.ply_dir}", f"No .ply files found: {args.ply_dir}"))
    mesh_dir = os.path.join(args.out_dir, "meshes")
    os.makedirs(mesh_dir, exist_ok=True)
    print(tr(f"{len(files)} コマを {args.num_parts} 部位に分けます...",
             f"Splitting {len(files)} frames into {args.num_parts} parts..."))

    frames, centers = [], None
    for fname in files:
        points = load_points(os.path.join(args.ply_dir, fname), args.opacity_threshold)
        points = downsample(main_body(points, args.main_body), args.max_points)
        labels = np.full(len(points), -1)
        if len(points) >= args.num_parts:
            labels, centers = cluster_tracked(points, args.num_parts, centers)
        else:
            print(tr(f"  {fname}: 点が足りないので、前後のコマの位置に小さな立方体を置きます ({len(points)} 点)",
                     f"  {fname}: too few points ({len(points)}), placing small cubes at the part positions of the neighboring frames"))
        frames.append((points, labels, centers))
    first = next((c for _, _, c in frames if c is not None), None)
    if first is None:
        sys.exit(tr("どのコマも点が足りません。--opacity-threshold を下げてください。",
                    "Every frame has too few points. Lower --opacity-threshold."))
    for i, (fname, (points, labels, centers)) in enumerate(zip(files, frames)):
        obj_name = f"frame_{i:05d}.obj"
        write_obj(os.path.join(mesh_dir, obj_name), build_parts(points, labels, first if centers is None else centers))
        print(f"  {fname}  ->  {obj_name}", flush=True)

    with open(os.path.join(args.out_dir, "collider_meta.json"), "w") as f:
        json.dump({"fps": args.fps, "num_parts": args.num_parts, "frame_count": len(files)}, f, indent=2)
    print(tr(f"書き出し: {mesh_dir}", f"Wrote: {mesh_dir}"))


if __name__ == "__main__":
    main()
