#!/usr/bin/env python3
"""
コマごとの PLY (time_XXXXX.ply) から、道具の、決まった色の部分の軸を追い、
tool_track.json に書き出す (Unity の SplatToolTrack が読み、その軸に棒を置く)。
道具全体が同じ色でなくてよい。色の部分が、道具の軸に沿って細長ければ追える。

  1. 道具の色のガウスを HSV で選ぶ
  2. コマごとに直線を当てはめる (不透明度で重み付けした主成分)
  3. 長さを一定にし、外れたコマを補間して、前後のコマでならす
色の部分の両端のうち、人に近い側を grip、遠い側を tip とする。
"""

import argparse
import glob
import json
import os
import sys

import numpy as np
from plyfile import PlyData

from fdgs_lang import tr

C0 = 0.28209479177387814   # 球面調和の 0 次の係数


def load(path):
    v = PlyData.read(path)["vertex"]
    X = np.stack([v["x"], v["y"], v["z"]], 1).astype(np.float64)
    rgb = np.clip(0.5 + C0 * np.stack([v["f_dc_0"], v["f_dc_1"], v["f_dc_2"]], 1), 0, 1)
    op = 1 / (1 + np.exp(-np.asarray(v["opacity"], np.float64)))
    return X, rgb, op


def hsv(rgb):
    """色相は OpenCV と同じ 0-180"""
    mx, mn = rgb.max(1), rgb.min(1)
    d = mx - mn + 1e-9
    r, g, b = rgb.T
    h = np.where(mx == r, (g - b) / d % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 30
    s = np.where(mx > 0, d / (mx + 1e-9), 0)
    return h, s, mx


def in_hue(h, rng):
    """色相が [lo, hi] に入るか。lo > hi なら 180 をまたぐ範囲 (赤など)"""
    lo, hi = rng
    return ((h >= lo) & (h <= hi)) if lo <= hi else ((h >= lo) | (h <= hi))


def is_outlier(f, idx, mid, dirs, max_shift, max_angle=15, reach=3):
    """前後のコマを結んだ動きからずれているか。速く動いている間は、1 コマ分の動きまでのずれを許す。"""
    near = idx[(np.abs(idx - f) <= reach) & (idx != f)]
    if len(near) < 3:
        return False
    before, after = near[near < f], near[near > f]
    if len(before) and len(after):
        pairs = [(a, b) for a in before for b in after]
    else:
        pairs = list(zip(near[:-1], near[1:]))   # 端のコマは、片側の動きを延ばして比べる
    t = np.array([(f - a) / (b - a) for a, b in pairs])[:, None]
    a, b = np.array(pairs).T
    shift = np.linalg.norm(np.median(mid[a] + t * (mid[b] - mid[a]), 0) - mid[f])
    d = np.median(dirs[a] + t * (dirs[b] - dirs[a]), 0)
    angle = np.degrees(np.arccos(np.clip(dirs[f] @ d / max(np.linalg.norm(d), 1e-9), -1, 1)))

    gap = np.diff(near)
    step = np.median(np.linalg.norm(np.diff(mid[near], axis=0), axis=1) / gap)
    turn = np.median(np.degrees(np.arccos(np.clip((dirs[near[:-1]] * dirs[near[1:]]).sum(1), -1, 1))) / gap)
    return shift > max(max_shift, step) or angle > max(max_angle, turn)


def main():
    ap = argparse.ArgumentParser(description=tr(__doc__, "Follow the axis of the colored part of a tool in per-frame 3DGS PLY files and write it to tool_track.json."),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dynamic", required=True, help=tr("コマごとの PLY (time_XXXXX.ply) のフォルダ",
                                                        "folder of per-frame PLY files (time_XXXXX.ply)"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--hue", type=float, nargs=2, default=[3, 22],
                    help=tr("色相 (OpenCV の 0-180)。既定はオレンジ。1 つ目 > 2 つ目なら 180 をまたぐ (赤: 170 8)",
                            "hue range (OpenCV 0-180), orange by default. If the first value is larger, the range wraps around 180 (red: 170 8)"))
    ap.add_argument("--min-sat", type=float, default=0.7, help=tr("鮮やかさの下限。低いと肌も拾う",
                                                                  "minimum saturation. Low values also pick up skin"))
    ap.add_argument("--min-val", type=float, default=0.45, help=tr("明るさの下限", "minimum brightness"))
    ap.add_argument("--min-opacity", type=float, default=0.2)
    ap.add_argument("--min-points", type=int, default=30, help=tr("選ばれたガウスがこれ未満のコマは、見えていないとして補間する",
                                                                  "a frame with fewer selected Gaussians than this is treated as not visible and interpolated"))
    ap.add_argument("--smooth", type=int, default=7, help=tr("前後何コマでならすか (1 ならならさない)",
                                                             "number of frames used for smoothing (1 = off)"))
    ap.add_argument("--outlier", type=float, default=0.2,
                    help=tr("前後のコマの動きから、道具の長さのこの割合以上、または向きが 15 度以上ずれたコマを捨てて補間する (0 で無効)",
                            "drop and interpolate a frame that is off the motion of its neighbors by this fraction of the tool length, or by 15 degrees or more (0 = off)"))
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--radius", type=float, default=0.0, help=tr("棒の太さ (半径、学習データの単位)。0 なら色の部分の太さから決める",
                                                                 "rod radius (training data units). 0 = from the thickness of the colored part"))
    args = ap.parse_args()

    files = sorted(glob.glob(os.path.join(args.dynamic, "time_*.ply")))
    if not files:
        sys.exit(tr(f"time_XXXXX.ply が見つかりません: {args.dynamic}", f"time_XXXXX.ply not found: {args.dynamic}"))
    NF = len(files)
    mid = np.full((NF, 3), np.nan)
    dirs = np.full((NF, 3), np.nan)
    spans = np.full(NF, np.nan)
    widths = np.full(NF, np.nan)
    person = np.zeros((NF, 3))
    counts = np.zeros(NF, int)
    for f, p in enumerate(files):
        X, rgb, op = load(p)
        solid = X[op > 0.5]
        if len(solid):
            person[f] = np.median(solid, 0)
        h, s, v = hsv(rgb)
        sel = in_hue(h, args.hue) & (s >= args.min_sat) & (v >= args.min_val) & (op >= args.min_opacity)
        counts[f] = sel.sum()
        if counts[f] < args.min_points:
            continue
        P, w = X[sel], op[sel]
        # 離れた所にある同じ色の点を除く
        c = np.median(P, 0)
        for _ in range(2):
            dist = np.linalg.norm(P - c, axis=1)
            keep = dist <= np.percentile(dist, 95) * 1.2
            P, w = P[keep], w[keep]
            c = (P * w[:, None]).sum(0) / w.sum()
        cov = ((P - c) * w[:, None]).T @ (P - c) / w.sum()
        d = np.linalg.eigh(cov)[1][:, 2]
        along = (P - c) @ d
        a, b = np.percentile(along, [2, 98])
        mid[f] = c + d * (a + b) / 2
        dirs[f] = d
        spans[f] = b - a
        widths[f] = np.percentile(np.linalg.norm(P - c - along[:, None] * d, axis=1), 85)
    ok = ~np.isnan(spans)
    print(tr(f"道具の色のガウス: 中央値 {int(np.median(counts))} 個/コマ、見えたコマ {ok.sum()} / {NF}",
             f"Tool-colored Gaussians: median {int(np.median(counts))} per frame, visible in {ok.sum()} / {NF} frames"), flush=True)
    if not ok.any():
        sys.exit(tr("道具の色のガウスが見つかりません。道具の色か、拾う色の範囲を変えてください。",
                    "No tool-colored Gaussians found. Change the tool color or the color range."))
    L = float(np.percentile(spans[ok], 80))

    # 主成分の符号は不定なので、前のコマに向きをそろえてから、人から遠い側が先端になるコマの多いほうを選ぶ
    seen = np.nonzero(ok)[0]
    for a, b in zip(seen[:-1], seen[1:]):
        if dirs[b] @ dirs[a] < 0:
            dirs[b] = -dirs[b]
    away = mid[seen] - person[seen]
    if np.sum((dirs[seen] * away).sum(1) / np.maximum(np.linalg.norm(away, axis=1), 1e-9)) < 0:
        dirs[seen] = -dirs[seen]

    # 外れたコマを捨てる
    if args.outlier > 0:
        idx = np.nonzero(ok)[0]
        bad = [int(f) for f in idx if is_outlier(f, idx, mid, dirs, args.outlier * L)]
        if len(bad) < len(idx):
            ok[bad] = False
            print(tr(f"外れとして捨てたコマ: {bad if bad else 'なし'}", f"Frames dropped as outliers: {bad if bad else 'none'}"), flush=True)

    # 見えないコマ・捨てたコマを前後から補間する
    idx = np.nonzero(ok)[0]
    edges = np.concatenate([[-1], idx, [NF]])
    gaps = [f"{a + 1}-{b - 1}" for a, b in zip(edges[:-1], edges[1:]) if b - a > 5]
    if gaps:
        print(tr(f"注意: 色の部分が 5 コマ以上続けて見えません (コマ {', '.join(gaps)})。この間の棒の位置は当てになりません。"
                 "学習結果に道具が写っているか、拾う色の範囲を確かめてください。",
                 f"Warning: the colored part is not visible for 5 frames or more (frames {', '.join(gaps)}). The rod is not reliable there. "
                 "Check that the tool is visible in the trained result, and check the color range."), flush=True)
    for f in np.nonzero(~ok)[0]:
        lo, hi = idx[idx < f], idx[idx > f]
        a = lo[-1] if len(lo) else hi[0]
        b = hi[0] if len(hi) else lo[-1]
        s = 0.0 if a == b else (f - a) / (b - a)
        mid[f] = (1 - s) * mid[a] + s * mid[b]
        d = (1 - s) * dirs[a] + s * dirs[b]
        dirs[f] = d / np.linalg.norm(d)

    if args.smooth > 1:
        half = args.smooth // 2
        raw_mid, raw_dirs = mid.copy(), dirs.copy()
        for f in range(NF):
            sl = slice(max(0, f - half), min(NF, f + half + 1))
            mid[f] = raw_mid[sl].mean(0)
            d = raw_dirs[sl].sum(0)
            dirs[f] = d / np.linalg.norm(d)

    grip = mid - dirs * L / 2
    tip = mid + dirs * L / 2
    radius = args.radius if args.radius > 0 else float(np.median(widths[ok]))
    print(tr(f"長さ {L:.3f}、太さ (半径) {radius:.4f} (学習データの単位)", f"Length {L:.3f}, radius {radius:.4f} (training data units)"), flush=True)
    out = {
        "fps": args.fps, "length": L, "radius": radius,
        # measured = false は補間したコマ
        "frames": [{"grip": grip[f].round(6).tolist(), "tip": tip[f].round(6).tolist(), "measured": bool(ok[f])}
                   for f in range(NF)],
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(tr(f"書き出し: {args.out}", f"Wrote: {args.out}"))


if __name__ == "__main__":
    main()
