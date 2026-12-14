#!/usr/bin/env python3
"""
COLMAP のテキスト形式 (<scene>/sparse/0 の cameras.txt / images.txt) からカメラを読む。

対応: PINHOLE / SIMPLE_PINHOLE。1 カメラ 1 枚、画像名は camXX_YYYY.png を前提とする。
"""

import os

import numpy as np

from fdgs_lang import tr


def qvec2rotmat(q):
    w, x, y, z = q
    return np.array([
        [1 - 2 * y * y - 2 * z * z, 2 * x * y - 2 * w * z, 2 * z * x + 2 * w * y],
        [2 * x * y + 2 * w * z, 1 - 2 * x * x - 2 * z * z, 2 * y * z - 2 * w * x],
        [2 * z * x - 2 * w * y, 2 * y * z + 2 * w * x, 1 - 2 * x * x - 2 * y * y]])


def read_model(sparse_dir):
    """カメラ名順の [{cam, K, R, t, w, h, P}] を返す。"""
    cams = {}
    with open(os.path.join(sparse_dir, "cameras.txt"), encoding="utf-8") as f:
        for line in f:
            e = line.split()
            if not e or e[0].startswith("#"):
                continue
            cid, model, w, h = int(e[0]), e[1], int(e[2]), int(e[3])
            p = list(map(float, e[4:]))
            if model == "SIMPLE_PINHOLE":
                K = np.array([[p[0], 0, p[1]], [0, p[0], p[2]], [0, 0, 1]])
            elif model == "PINHOLE":
                K = np.array([[p[0], 0, p[2]], [0, p[1], p[3]], [0, 0, 1]])
            else:
                raise SystemExit(tr(f"未対応のカメラモデルです: {model} (PINHOLE / SIMPLE_PINHOLE のみ)",
                                    f"Unsupported camera model: {model} (only PINHOLE / SIMPLE_PINHOLE)"))
            cams[cid] = (K, w, h)

    views = []
    with open(os.path.join(sparse_dir, "images.txt"), encoding="utf-8") as f:
        lines = [l for l in f if not l.startswith("#")]
    for i in range(0, len(lines), 2):   # 2 行で 1 枚 (2 行目は特徴点)
        e = lines[i].split()
        if not e:
            continue
        R = qvec2rotmat(np.array(list(map(float, e[1:5]))))
        t = np.array(list(map(float, e[5:8])))
        K, w, h = cams[int(e[8])]
        views.append(dict(cam=e[9].split("_")[0], K=K, R=R, t=t, w=w, h=h, P=K @ np.hstack([R, t[:, None]])))
    return sorted(views, key=lambda v: v["cam"])
