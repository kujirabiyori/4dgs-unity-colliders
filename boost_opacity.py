#!/usr/bin/env python3
"""
コマごとの PLY (time_XXXXX.ply) で、人の中にあるガウスの不透明度を強める。
  o' = 1 - (1 - o)^gamma

黒い背景の前で撮った人は、半透明のまま学習されて別の背景の前で透けることがある。
ガウスの中心を各カメラに写し、人のマスクに --min-cams 台以上で入るものだけを強める。
"""

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image
from plyfile import PlyData, PlyElement

from colmap_io import read_model
from fdgs_lang import tr


def main():
    ap = argparse.ArgumentParser(description=tr(__doc__, "Raise the opacity of the Gaussians on the person, so that the person does not look transparent."),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ply-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--scene", required=True, help=tr("カメラ (sparse/0 の cameras.txt / images.txt) のあるフォルダ",
                                                      "folder with the cameras (cameras.txt / images.txt in sparse/0)"))
    ap.add_argument("--fgmask", required=True, help=tr("人のマスク camXX/frame_NNNNN.png (コマ番号 = PLY の番号 + 1)",
                                                       "person masks camXX/frame_NNNNN.png (frame number = PLY number + 1)"))
    ap.add_argument("--gamma", type=float, default=3.0)
    ap.add_argument("--min-cams", type=int, default=3, help=tr("マスクに入るカメラがこの台数以上なら強める",
                                                               "boost a Gaussian if it is inside the mask in at least this many cameras"))
    ap.add_argument("--max-size", type=float, default=0.15,
                    help=tr("一番長い軸がこれ以上のガウスは強めない (学習データの単位、0 = 制限なし)。周りのもやを濃くしないため",
                            "do not boost Gaussians whose longest axis is this large or larger (training data units, 0 = no limit), so that haze stays thin"))
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    views = read_model(os.path.join(args.scene, "sparse", "0"))
    if not any(os.path.isdir(os.path.join(args.fgmask, v["cam"])) for v in views):
        sys.exit(tr(f"人のマスクが見つかりません: {os.path.join(args.fgmask, views[0]['cam'] if views else 'camXX')}",
                    f"Person masks not found: {os.path.join(args.fgmask, views[0]['cam'] if views else 'camXX')}"))
    files = sorted(f for f in os.listdir(args.ply_dir) if f.startswith("time_") and f.endswith(".ply"))
    if not files:
        sys.exit(tr(f"time_XXXXX.ply が見つかりません: {args.ply_dir}", f"time_XXXXX.ply not found: {args.ply_dir}"))
    os.makedirs(args.out_dir, exist_ok=True)

    def boost(f):
        k = int(f[5:10])
        v = PlyData.read(os.path.join(args.ply_dir, f))["vertex"].data.copy()
        xyz = np.stack([v["x"], v["y"], v["z"]], 1).astype(np.float64)
        inside = np.zeros(len(v), np.int32)
        for view in views:
            mask_path = os.path.join(args.fgmask, view["cam"], f"frame_{k + 1:05d}.png")
            if not os.path.exists(mask_path):
                continue
            mask = np.asarray(Image.open(mask_path).convert("L")) > 127
            H, W = mask.shape
            pc = xyz @ view["R"].T + view["t"]
            uv = pc @ view["K"].T
            z = pc[:, 2]
            ok = z > 1e-6
            col = np.full(len(v), -1, np.int64)
            row = np.full(len(v), -1, np.int64)
            # マスクの解像度がカメラと違っても合わせる
            col[ok] = np.floor(np.floor(uv[ok, 0] / z[ok]) * W / view["w"])
            row[ok] = np.floor(np.floor(uv[ok, 1] / z[ok]) * H / view["h"])
            ok &= (col >= 0) & (col < W) & (row >= 0) & (row < H)
            inside[ok] += mask[row[ok], col[ok]]
        sel = inside >= args.min_cams
        if args.max_size > 0:
            size = np.exp(np.stack([v["scale_0"], v["scale_1"], v["scale_2"]], 1).astype(np.float64)).max(1)
            sel &= size < args.max_size
        o = 1.0 / (1.0 + np.exp(-v["opacity"][sel].astype(np.float64)))
        o = np.clip(1.0 - (1.0 - o) ** args.gamma, 1e-6, 1 - 1e-6)
        v["opacity"][sel] = np.log(o / (1.0 - o))
        PlyData([PlyElement.describe(v, "vertex")], text=False).write(os.path.join(args.out_dir, f))
        return k, len(v), int(sel.sum())

    with ThreadPoolExecutor(args.workers) as ex:
        res = list(ex.map(boost, files))
    for k, n, s in res[::max(1, len(res) // 6)]:
        print(tr(f"コマ {k}: {n} 個のうち {s} 個 ({s / max(n, 1) * 100:.0f}%) を強めた",
                 f"Frame {k}: boosted {s} of {n} Gaussians ({s / max(n, 1) * 100:.0f}%)"), flush=True)
    print(tr(f"書き出し: {args.out_dir} ({len(res)} コマ、gamma {args.gamma})",
             f"Wrote: {args.out_dir} ({len(res)} frames, gamma {args.gamma})"))


if __name__ == "__main__":
    main()
