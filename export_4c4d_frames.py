#!/usr/bin/env python3
"""
4C4D の学習結果 (chkpntXXXX.pth) から、コマごとの 3DGS の PLY (time_XXXXX.ply) を書き出す。

4D ガウスを時刻 t で切って 3D にする。計算は 4C4D の描画と同じ:
  位置    : xyz + cov12 / cov_tt * (t - t_i)
  形      : cov11 - cov12 cov12^T / cov_tt
  不透明度: sigmoid(opacity) * exp(-0.5 (t - t_i)^2 / cov_tt)
  色      : 時間方向の成分を足して、普通の 3 次の球面調和にする
背景の環境マップ (env_map) は 3DGS にできないので書き出さない。

コマ k の時刻は 10 * k / コマ数。カメラごとの撮影のずれを 4C4D に足して学習した場合は、
<scene>/time_offsets.json ({"offsets": {"cam01": 0.0, ...}}、単位はコマ) を置くと合わせる。

4C4D の環境で、4C4D のフォルダの中から実行する (または環境変数 FOURC4D_ROOT で指定する):
  python <このフォルダ>/export_4c4d_frames.py --ckpt <chkpntXXXX.pth> --scene <データ> --out <出力>
  人と背景に分ける: ... --split --cylinder=cx,cy,cz,ux,uy,uz,半径,高さ --min-height 0.15
"""

import argparse
import json
import math
import os
import sys

import numpy as np
import torch
from PIL import Image
from plyfile import PlyData, PlyElement

from colmap_io import read_model
from fdgs_lang import tr

FOURC4D_ROOT = os.environ.get("FOURC4D_ROOT") or os.getcwd()
if not os.path.isfile(os.path.join(FOURC4D_ROOT, "utils", "general_utils.py")):
    sys.exit(tr(f"4C4D のフォルダが見つかりません: {FOURC4D_ROOT}\n"
                "4C4D のフォルダの中で実行するか、環境変数 FOURC4D_ROOT に 4C4D のフォルダを指定してください。",
                f"4C4D folder not found: {FOURC4D_ROOT}\n"
                "Run this inside the 4C4D folder, or set the environment variable FOURC4D_ROOT to it."))
sys.path.insert(0, FOURC4D_ROOT)
from utils.general_utils import build_scaling_rotation_4d  # noqa: E402

TIME_DURATION = 10.0   # 4C4D の時刻の範囲 (0〜10)


def read_offsets(scene):
    path = os.path.join(scene, "time_offsets.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("offsets", {})


def frame_times(scene):
    """コマ k の時刻 (0〜10) を返す。time_offsets.json があれば、基準カメラのコマの時刻"""
    images = [f for f in os.listdir(os.path.join(scene, "images")) if f.endswith(".png")]
    n = max(int(f[-8:-4]) for f in images) + 1
    offsets = read_offsets(scene)
    vals = list(offsets.values()) or [0.0]
    lo = -max(max(vals), 0.0)
    span = ((n - 1) - min(min(vals), 0.0)) - lo + 1.0
    return [(k - lo) / (span / TIME_DURATION) for k in range(n)]


def load_ckpt(path):
    params, it = torch.load(path, map_location="cuda")
    g = dict(xyz=params[1], f_dc=params[2], f_rest=params[3], scaling=params[4],
             rotation=params[5], opacity=params[6], t=params[14], scaling_t=params[15], rotation_r=params[16],
             rot_4d=params[17], active_sh_t=params[19])
    assert g["rot_4d"], tr("rot_4d=False の学習結果には未対応", "models trained with rot_4d=False are not supported")
    return {k: (v.detach().float() if torch.is_tensor(v) else v) for k, v in g.items()}, it


def cov_4d(g):
    """4D の共分散 (N, 4, 4)"""
    s = torch.exp(torch.cat([g["scaling"], g["scaling_t"]], 1))
    L = build_scaling_rotation_4d(s, torch.nn.functional.normalize(g["rotation"], dim=-1),
                                  torch.nn.functional.normalize(g["rotation_r"], dim=-1))
    return L @ L.transpose(1, 2)


def select(g, mask):
    """ガウスごとの値だけを mask で絞る"""
    n = len(g["xyz"])
    return {k: (v[mask] if torch.is_tensor(v) and v.dim() > 0 and len(v) == n else v) for k, v in g.items()}


@torch.no_grad()
def condition(g, t, min_opacity=0.005):
    """時刻 t の 3D ガウス (位置・3x3 共分散・不透明度・3 次の SH 16 個) を返す"""
    S = cov_4d(g)
    cov11, cov12, ctt = S[:, :3, :3], S[:, :3, 3], S[:, 3, 3]
    dt = t - g["t"][:, 0]
    marg = torch.exp(-0.5 * dt * dt / ctt)
    opa = torch.sigmoid(g["opacity"][:, 0]) * marg
    keep = (marg > 0.05) & (opa > min_opacity)
    xyz = g["xyz"] + cov12 / ctt[:, None] * dt[:, None]
    cov = cov11 - cov12[:, :, None] @ cov12[:, None, :] / ctt[:, None, None]
    sh = torch.cat([g["f_dc"], g["f_rest"]], 1)  # (N, 48, 3) = 空間 16 x 時間 (1, cos1, cos2)
    sh3 = sh[:, :16].clone()
    if g["active_sh_t"] > 0:
        sh3 += torch.cos(2 * math.pi * dt / TIME_DURATION)[:, None, None] * sh[:, 16:32]
    if g["active_sh_t"] > 1:
        sh3 += torch.cos(2 * math.pi * 2 * dt / TIME_DURATION)[:, None, None] * sh[:, 32:48]
    return xyz[keep], cov[keep], opa[keep], sh3[keep]


def cov_to_scale_rot(cov):
    # GPU の eigh は一度に 200 万個前後までなので、分けて解く
    ev, evec = (torch.cat(x) for x in zip(*(torch.linalg.eigh(c) for c in cov.double().split(500000))))
    ev = ev.clamp_min(1e-12)
    det = torch.det(evec)
    evec[:, :, 2] *= torch.where(det < 0, -1.0, 1.0)[:, None].to(evec.dtype)
    # 回転行列 -> 四元数 (w, x, y, z)
    m = evec
    tr = m[:, 0, 0] + m[:, 1, 1] + m[:, 2, 2]
    q = torch.zeros((len(m), 4), dtype=m.dtype, device=m.device)
    c0 = tr > 0
    c1 = (~c0) & (m[:, 0, 0] > m[:, 1, 1]) & (m[:, 0, 0] > m[:, 2, 2])
    c2 = (~c0) & (~c1) & (m[:, 1, 1] > m[:, 2, 2])
    c3 = (~c0) & (~c1) & (~c2)
    s = torch.sqrt(tr[c0] + 1.0) * 2
    q[c0] = torch.stack([0.25 * s, (m[c0, 2, 1] - m[c0, 1, 2]) / s, (m[c0, 0, 2] - m[c0, 2, 0]) / s, (m[c0, 1, 0] - m[c0, 0, 1]) / s], 1)
    s = torch.sqrt(1.0 + m[c1, 0, 0] - m[c1, 1, 1] - m[c1, 2, 2]) * 2
    q[c1] = torch.stack([(m[c1, 2, 1] - m[c1, 1, 2]) / s, 0.25 * s, (m[c1, 0, 1] + m[c1, 1, 0]) / s, (m[c1, 0, 2] + m[c1, 2, 0]) / s], 1)
    s = torch.sqrt(1.0 + m[c2, 1, 1] - m[c2, 0, 0] - m[c2, 2, 2]) * 2
    q[c2] = torch.stack([(m[c2, 0, 2] - m[c2, 2, 0]) / s, (m[c2, 0, 1] + m[c2, 1, 0]) / s, 0.25 * s, (m[c2, 1, 2] + m[c2, 2, 1]) / s], 1)
    s = torch.sqrt(1.0 + m[c3, 2, 2] - m[c3, 0, 0] - m[c3, 1, 1]) * 2
    q[c3] = torch.stack([(m[c3, 1, 0] - m[c3, 0, 1]) / s, (m[c3, 0, 2] + m[c3, 2, 0]) / s, (m[c3, 1, 2] + m[c3, 2, 1]) / s, 0.25 * s], 1)
    return torch.sqrt(ev).float(), torch.nn.functional.normalize(q.float(), dim=-1)


def write_ply(path, xyz, scale, rot, opa, sh3):
    n = xyz.shape[0]
    f_dc = sh3[:, 0, :]                                  # (N, 3)
    f_rest = sh3[:, 1:, :].transpose(1, 2).reshape(n, -1)  # (N, 45) 色ごとに 15 個ずつ
    logit = torch.log(opa.clamp(1e-6, 1 - 1e-6) / (1 - opa.clamp(1e-6, 1 - 1e-6)))
    cols = ["x", "y", "z", "nx", "ny", "nz"] + [f"f_dc_{i}" for i in range(3)] + [f"f_rest_{i}" for i in range(45)] + \
           ["opacity"] + [f"scale_{i}" for i in range(3)] + [f"rot_{i}" for i in range(4)]
    data = torch.cat([xyz, torch.zeros_like(xyz), f_dc, f_rest, logit[:, None], torch.log(scale), rot], 1).cpu().numpy()
    el = np.empty(n, dtype=[(c, "f4") for c in cols])
    for i, c in enumerate(cols):
        el[c] = data[:, i]
    PlyData([PlyElement.describe(el, "vertex")]).write(path)


@torch.no_grad()
def check_render(g, t, scene, cam_name, out_png):
    """4C4D の 4D のままの描画と、書き出した 3D の描画を並べて保存し、差 (PSNR) を返す"""
    from diff_gaussian_rasterization import GaussianRasterizationSettings, GaussianRasterizer
    from utils.graphics_utils import getWorld2View2, getProjectionMatrix, focal2fov
    v = [v for v in read_model(os.path.join(scene, "sparse", "0")) if v["cam"] == cam_name][0]
    W, H = v["w"] // 2, v["h"] // 2
    fx, fy = v["K"][0, 0] / 2, v["K"][1, 1] / 2
    fovx, fovy = focal2fov(fx, W), focal2fov(fy, H)
    wv = torch.tensor(getWorld2View2(v["R"].T, v["t"])).transpose(0, 1).cuda().float()
    pr = getProjectionMatrix(znear=0.01, zfar=100.0, fovX=fovx, fovY=fovy).transpose(0, 1).cuda().float()
    full = wv.unsqueeze(0).bmm(pr.unsqueeze(0)).squeeze(0)
    campos = wv.inverse()[3, :3]

    def rast(dim, deg_t):
        st = GaussianRasterizationSettings(image_height=H, image_width=W, tanfovx=math.tan(fovx / 2), tanfovy=math.tan(fovy / 2),
                                           bg=torch.zeros(3, device="cuda"), scale_modifier=1.0, viewmatrix=wv, projmatrix=full,
                                           sh_degree=3, sh_degree_t=deg_t, campos=campos, timestamp=t,
                                           time_duration=TIME_DURATION, rot_4d=(dim == 4), gaussian_dim=dim,
                                           force_sh_3d=False, prefiltered=False, debug=False)
        return GaussianRasterizer(raster_settings=st)

    n = g["xyz"].shape[0]
    img4 = rast(4, g["active_sh_t"])(
        means3D=g["xyz"], means2D=torch.zeros_like(g["xyz"]), shs=torch.cat([g["f_dc"], g["f_rest"]], 1),
        colors_precomp=None, flow_2d=torch.zeros((n, 2), device="cuda"), opacities=torch.sigmoid(g["opacity"]),
        ts=g["t"], scales=torch.exp(g["scaling"]), scales_t=torch.exp(g["scaling_t"]),
        rotations=torch.nn.functional.normalize(g["rotation"], dim=-1),
        rotations_r=torch.nn.functional.normalize(g["rotation_r"], dim=-1), cov3D_precomp=None)[0]
    xyz, cov, opa, sh3 = condition(g, t, min_opacity=0.0)
    scale, rot = cov_to_scale_rot(cov)
    m = xyz.shape[0]
    img3 = rast(3, 0)(
        means3D=xyz, means2D=torch.zeros_like(xyz), shs=sh3, colors_precomp=None, flow_2d=torch.zeros((m, 2), device="cuda"),
        opacities=opa[:, None], ts=None, scales=scale, scales_t=None, rotations=rot, rotations_r=None, cov3D_precomp=None)[0]
    a, b = img4.clamp(0, 1), img3.clamp(0, 1)
    psnr = -10 * torch.log10(((a - b) ** 2).mean()).item()
    Image.fromarray((torch.cat([a, b], 2).permute(1, 2, 0).cpu().numpy() * 255).astype(np.uint8)).save(out_png)
    return psnr


@torch.no_grad()
def split_mask(g, args):
    """--cylinder の円柱に入るガウスを、人 (動く部分) にする。
    4C4D のガウスは時刻の幅を持つので、見えている時間 (時間の重み 0.05 超) の中での動きと位置で決める"""
    cx, cy, cz, ux, uy, uz, rad, hgt = [float(x) for x in args.cylinder.split(",")]
    c = torch.tensor([cx, cy, cz], device="cuda")
    u = torch.tensor([ux, uy, uz], device="cuda")
    u = u / u.norm()
    S = cov_4d(g)
    ctt = S[:, 3, 3]
    vel = S[:, :3, 3] / ctt[:, None]               # 時刻 1 あたりの位置の変化
    half = torch.sqrt(2 * math.log(20.0) * ctt)    # 時間の重みが 0.05 になるまでの長さ
    t0 = (g["t"][:, 0] - half).clamp(0, TIME_DURATION)
    t1 = (g["t"][:, 0] + half).clamp(0, TIME_DURATION)
    moving = vel.norm(dim=1) * (t1 - t0) > args.threshold
    inside = torch.zeros(len(ctt), dtype=torch.bool, device="cuda")
    for a in torch.linspace(0, 1, 8):
        tt = t0 + (t1 - t0) * a
        p = g["xyz"] + vel * (tt - g["t"][:, 0])[:, None]
        r = p - c
        h = r @ u
        inside |= ((r - h[:, None] * u).norm(dim=1) <= rad) & (h >= args.min_height) & (h <= hgt)
    tc = g["t"][:, 0].clamp(0, TIME_DURATION)
    r0 = g["xyz"] + vel * (tc - g["t"][:, 0])[:, None] - c
    h0 = r0 @ u
    hor0 = (r0 - h0[:, None] * u).norm(dim=1)
    still_ok = (hor0 <= (args.all_radius or rad)) & (h0 >= args.min_height)
    if args.static_max_height > 0:
        still_ok &= h0 <= args.static_max_height
    dyn = inside & (h0 >= args.min_height) & (moving | still_ok)
    return dyn, tc


@torch.no_grad()
def mask_keep(g, idx, times, tc, args):
    """人のマスクで、人以外のガウスを除く。idx: 調べるガウスの番号。残すなら True。
      - 見えている時間のコマ (--mask-step おき + 中心の時刻) で全カメラに投影し、マスクに --mask-cams 台以上で
        入るコマが --mask-frac 以上なら残す
      - --protect / --protect-warm に当てはまるものは残す
      - --dark に当てはまるものは消す"""
    views = read_model(os.path.join(args.scene, "sparse", "0"))
    offs = read_offsets(args.scene)
    n_frames = len(times)
    sub = select(g, idx)
    tci = tc[idx]
    S = cov_4d(sub)
    ctt = S[:, 3, 3]
    vel = S[:, :3, 3] / ctt[:, None]
    n = len(idx)
    strict_c, strict_f = 4, 0.5
    if args.dark:
        _, strict_c, strict_f, _ = [float(x) for x in args.dark.split(",")]
        strict_c = int(strict_c)
    good = torch.zeros(n, device="cuda")
    good_s = torch.zeros(n, device="cuda")
    tested = torch.zeros(n, device="cuda")
    Ps = [(torch.tensor(v["P"], dtype=torch.float32, device="cuda"), v["cam"]) for v in views]
    ks = list(range(0, n_frames, args.mask_step))
    for k in ks + [None]:
        if k is None:          # 中心の時刻 (短い時間しか見えないガウスも 1 回は調べる)
            t = tci
            fr = (t / TIME_DURATION * n_frames).round().clamp(0, n_frames - 1)
        else:
            t = torch.full((n,), times[k], device="cuda")
            fr = None
        dt = t - sub["t"][:, 0]
        alive = torch.exp(-0.5 * dt * dt / ctt) > 0.05
        if k is None:
            alive = torch.ones_like(alive)
        X = sub["xyz"] + vel * dt[:, None]
        Xh = torch.cat([X, torch.ones((n, 1), device="cuda")], 1)
        inside = torch.zeros(n, device="cuda")
        visible = torch.zeros(n, device="cuda")
        for P, cam in Ps:
            off = float(offs.get(cam, 0.0))
            frames_needed = [int(round(min(max(k + off, 0), n_frames - 1)))] if k is not None else \
                sorted(set(int(x) for x in (fr + off).round().clamp(0, n_frames - 1).tolist()))
            x = Xh @ P.T
            z = x[:, 2]
            u = (x[:, 0] / z).round().long()
            w = (x[:, 1] / z).round().long()
            for j in frames_needed:
                mp = os.path.join(args.fgmask, cam, f"frame_{j + 1:05d}.png")
                if not os.path.exists(mp):
                    continue
                m = torch.from_numpy(np.asarray(Image.open(mp).convert("L")) > 127).cuda()
                sel = torch.ones(n, dtype=torch.bool, device="cuda") if k is not None else \
                    ((fr + off).round().clamp(0, n_frames - 1) == j)
                ok = sel & (z > 0) & (u >= 0) & (u < m.shape[1]) & (w >= 0) & (w < m.shape[0])
                visible += ok.float()
                hit = torch.zeros(n, dtype=torch.bool, device="cuda")
                hit[ok] = m[w[ok], u[ok]]
                inside += hit.float()
        vis1 = visible.clamp_min(1)
        good += (alive & (inside >= torch.minimum(torch.full_like(vis1, args.mask_cams), vis1))).float()
        good_s += (alive & (inside >= torch.minimum(torch.full_like(vis1, strict_c), vis1))).float()
        tested += alive.float()
    keep = good >= args.mask_frac * tested
    strict = good_s >= strict_f * tested
    print(tr(f"  マスク: {int(keep.sum())} / {n} がマスクの中 ({len(ks)} コマ + 中心の時刻で判定)",
             f"  mask: {int(keep.sum())} / {n} inside the masks ({len(ks)} frames + each Gaussian's center time)"), flush=True)
    X0 = sub["xyz"] + vel * (tci - sub["t"][:, 0])[:, None]
    if args.protect:
        cx, cy, cz, ux, uy, uz, rad = [float(x) for x in args.protect.split(",")]
        u_ = torch.tensor([ux, uy, uz], device="cuda")
        u_ = u_ / u_.norm()
        r0 = X0 - torch.tensor([cx, cy, cz], device="cuda")
        hor = (r0 - (r0 @ u_)[:, None] * u_).norm(dim=1)
        prot = hor <= rad
        print(tr(f"  体の芯の近くで残す: {int((prot & ~keep).sum())} 個",
                 f"  kept near the body axis: {int((prot & ~keep).sum())}"), flush=True)
        keep |= prot
    dc = sub["f_dc"][:, 0, :]
    rgb = (0.5 + 0.28209479 * dc).clamp(0, 1)    # 中心の時刻の色
    if sub["active_sh_t"] > 0:
        rgb = (0.5 + 0.28209479 * (dc + sub["f_rest"][:, 15, :] + (sub["f_rest"][:, 31, :] if sub["active_sh_t"] > 1 else 0))).clamp(0, 1)
    if args.protect_warm:
        warm = (rgb[:, 0] > 0.45) & (rgb[:, 0] - rgb[:, 2] > 0.25) & (rgb[:, 0] - rgb[:, 1] > 0.12)
        print(tr(f"  オレンジ系で残す: {int((warm & ~keep).sum())} 個",
                 f"  kept for orange-like color: {int((warm & ~keep).sum())}"), flush=True)
        keep |= warm
    if args.dark:
        lum_max, _, _, drad = [float(x) for x in args.dark.split(",")]
        lum = rgb @ torch.tensor([0.299, 0.587, 0.114], device="cuda")
        dark = (lum < lum_max) & ~strict & (hor > drad) & keep
        print(tr(f"  黒い破片として消す: {int(dark.sum())} 個", f"  removed as dark fragments: {int(dark.sum())}"), flush=True)
        keep &= ~dark
    return keep


def parse_frames(text, n_frames):
    """"0-209" や "0,116" をコマ番号の並びにする。空なら全部"""
    if not text:
        return list(range(n_frames))
    ks = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        ks += range(int(a), int(b or a) + 1)
    return ks


@torch.no_grad()
def export_split(g, times, ks, args):
    """<out>/static.ply (背景 1 つ) と <out>/dynamic/time_XXXXX.ply (人、コマごと) を書き出す"""
    dyn, tc = split_mask(g, args)
    print(tr(f"ガウス {len(dyn)} 個: 人 {int(dyn.sum())} / 背景 {int((~dyn).sum())}",
             f"{len(dyn)} Gaussians: person {int(dyn.sum())} / background {int((~dyn).sum())}"), flush=True)
    if args.fgmask:
        idx = torch.nonzero(dyn)[:, 0]
        keep = mask_keep(g, idx, times, tc, args)
        dyn[idx[~keep]] = False
        print(tr(f"マスクで除いた後: 人 {int(dyn.sum())} / 背景 {int((~dyn).sum())} (除いた分は背景へ)",
                 f"After masking: person {int(dyn.sum())} / background {int((~dyn).sum())} (removed ones go to the background)"), flush=True)
    # 背景は各ガウスの中心の時刻 (0〜10 に収める) の状態で 1 つの PLY にする
    xyz, cov, opa, sh3 = condition(select(g, ~dyn), tc[~dyn], args.min_opacity)
    scale, rot = cov_to_scale_rot(cov)
    os.makedirs(os.path.join(args.out, "dynamic"), exist_ok=True)
    write_ply(os.path.join(args.out, "static.ply"), xyz, scale, rot, opa, sh3)
    print(tr(f"static.ply: {xyz.shape[0]} 個", f"static.ply: {xyz.shape[0]} Gaussians"), flush=True)
    sub = select(g, dyn)
    for k in ks:
        xyz, cov, opa, sh3 = condition(sub, times[k], args.min_opacity)
        scale, rot = cov_to_scale_rot(cov)
        write_ply(os.path.join(args.out, "dynamic", f"time_{k:05d}.ply"), xyz, scale, rot, opa, sh3)
        if k % 30 == 0 or k == ks[-1]:
            print(tr(f"dynamic コマ {k}: {xyz.shape[0]} 個", f"dynamic frame {k}: {xyz.shape[0]} Gaussians"), flush=True)


def main():
    ap = argparse.ArgumentParser(description=tr(__doc__, "Export a trained 4C4D model (chkpntXXXX.pth) as one 3DGS PLY per frame. Run it in the 4C4D environment."),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--scene", required=True, help=tr("4C4D のデータ (images/ と sparse/0)",
                                                      "4C4D dataset (images/ and sparse/0)"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", default="", help=tr("書き出すコマ (例 0-209 や 0,116)。既定は全部",
                                                    "frames to export (e.g. 0-209 or 0,116). Default: all"))
    ap.add_argument("--min-opacity", type=float, default=0.005, help=tr("時刻での不透明度がこれ未満のガウスは書き出さない",
                                                                        "skip Gaussians whose opacity at that time is below this"))
    ap.add_argument("--check", default="", help=tr("このコマで 4D のままの描画と書き出した 3D の描画を比べる (例 0,116)",
                                                   "compare the native 4D rendering with the exported 3D one at these frames (e.g. 0,116)"))
    ap.add_argument("--check-cam", default="cam01")
    ap.add_argument("--split", action="store_true",
                    help=tr("人と背景に分けて <out>/static.ply と <out>/dynamic/ に書き出す",
                            "split into person and background: <out>/static.ply and <out>/dynamic/"))
    ap.add_argument("--cylinder", default="", help=tr("'cx,cy,cz,ux,uy,uz,半径,高さ' (人を囲む円柱。c = 床の中心、u = 上向き。学習データの単位)",
                                                      "'cx,cy,cz,ux,uy,uz,radius,height' (cylinder around the person. c = center on the floor, u = up direction, training data units)"))
    ap.add_argument("--threshold", type=float, default=0.15, help=tr("見えている間にこれ以上動くガウスを「動く」とする",
                                                                     "a Gaussian that moves at least this far while visible counts as moving"))
    ap.add_argument("--all-radius", type=float, default=0.0, help=tr("動かないガウスはこの半径の内側だけ人にする (0 = 円柱の半径)",
                                                                     "still Gaussians belong to the person only inside this radius (0 = cylinder radius)"))
    ap.add_argument("--static-max-height", type=float, default=0.0, help=tr("動かないガウスで床からこの高さより上は人にしない",
                                                                            "still Gaussians higher above the floor than this are not the person"))
    ap.add_argument("--min-height", type=float, default=0.0, help=tr("床からこの高さ未満は人にしない (床を背景へ)",
                                                                     "anything closer to the floor than this is not the person (the floor goes to the background)"))
    ap.add_argument("--fgmask", default="", help=tr("--split のとき、人のマスク (camXX/frame_NNNNN.png) で人以外を除く "
                                                    "(コマ番号は 1 始まり)",
                                                    "with --split, use person masks (camXX/frame_NNNNN.png, numbered from 1) to remove "
                                                    "everything else"))
    ap.add_argument("--mask-cams", type=int, default=2, help=tr("マスクに入るカメラがこの台数以上なら、そのコマは「中」",
                                                                "a frame counts as inside if at least this many cameras see the Gaussian inside the mask"))
    ap.add_argument("--mask-frac", type=float, default=0.3, help=tr("「中」のコマがこの割合以上なら残す",
                                                                    "keep a Gaussian if at least this fraction of frames is inside"))
    ap.add_argument("--mask-step", type=int, default=6, help=tr("何コマおきに調べるか", "check every n-th frame"))
    ap.add_argument("--protect", default="", help=tr("'cx,cy,cz,ux,uy,uz,半径'。この軸から半径以内はマスクの外でも残す",
                                                     "'cx,cy,cz,ux,uy,uz,radius'. Keep Gaussians within this radius of the axis even outside the masks"))
    ap.add_argument("--protect-warm", action="store_true", help=tr("オレンジ系の色のガウスはマスクの外でも残す",
                                                                   "keep orange-like Gaussians even outside the masks"))
    ap.add_argument("--dark", default="", help=tr("'明るさの上限,カメラ数,割合,軸からの距離'。暗く、マスクに厳しく (カメラ数・割合) 入らず、"
                                                  "--protect の軸から離れたガウスを消す (黒い背景の破片)。--protect と一緒に使う",
                                                  "'max brightness,cameras,fraction,distance from axis'. Remove dark Gaussians that fail this stricter mask test and "
                                                  "are away from the --protect axis (fragments of a black backdrop). Use with --protect"))
    args = ap.parse_args()
    if args.split and not args.cylinder:
        sys.exit(tr("--split には --cylinder が必要です", "--split needs --cylinder"))
    if args.dark and not args.protect:
        sys.exit(tr("--dark は --protect と一緒に指定してください", "--dark must be used with --protect"))

    g, it = load_ckpt(args.ckpt)
    times = frame_times(args.scene)
    print(tr(f"{args.ckpt}: {it} 回目、ガウス {g['xyz'].shape[0]} 個、コマ {len(times)}",
             f"{args.ckpt}: iteration {it}, {g['xyz'].shape[0]} Gaussians, {len(times)} frames"))
    os.makedirs(args.out, exist_ok=True)

    if args.check:
        for k in [int(x) for x in args.check.split(",")]:
            png = os.path.join(args.out, f"check_{k:05d}_{args.check_cam}.png")
            psnr = check_render(g, times[k], args.scene, args.check_cam, png)
            print(tr(f"確認 コマ {k} (t={times[k]:.3f}) {args.check_cam}: 4D と 3D の描画の差 PSNR {psnr:.1f} dB -> {png}",
                     f"Check frame {k} (t={times[k]:.3f}) {args.check_cam}: 4D vs 3D rendering PSNR {psnr:.1f} dB -> {png}"))

    ks = parse_frames(args.frames, len(times))
    if args.split:
        export_split(g, times, ks, args)
        print(tr(f"書き出し: {args.out}", f"Wrote: {args.out}"))
        return
    for k in ks:
        xyz, cov, opa, sh3 = condition(g, times[k], args.min_opacity)
        scale, rot = cov_to_scale_rot(cov)
        write_ply(os.path.join(args.out, f"time_{k:05d}.ply"), xyz, scale, rot, opa, sh3)
        if k % 20 == 0 or k == ks[-1]:
            print(tr(f"コマ {k}: {xyz.shape[0]} 個", f"Frame {k}: {xyz.shape[0]} Gaussians"), flush=True)
    print(tr(f"書き出し: {args.out}", f"Wrote: {args.out}"))


if __name__ == "__main__":
    main()
