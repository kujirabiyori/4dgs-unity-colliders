#!/usr/bin/env python3
"""
4DGS の学習結果を、コライダー付きで Unity に取り込む。

  [A]  コマごとの PLY を書き出す (4DGaussians / 4C4D。--skip-export なら --ply-dir を使う)
  [A2] 道具の軌跡を作る           (--tool-from-color)
  [A3] 人の不透明度を強める       (--boost-gamma)
  [B]  体のコライダーを作る       (--skip-colliders で飛ばす)
  [C]  Unity プロジェクトへコピー (--skip-deploy で飛ばす)
  [C'] Unity を起動して取り込む   (--unity-exe を指定したとき)

例 (PLY から):
  python run_pipeline.py --skip-export --ply-dir <PLY のフォルダ> --out-dir <出力> \\
    --unity-project <Unity プロジェクト> --unity-subdir 4DGS/Clip --unity-exe <Unity.exe>

例 (4DGaussians から。4DGaussians の Python 環境で実行する):
  python run_pipeline.py --fdgs-repo <4DGaussians> --model-path <モデル> --configs arguments/dnerf/<name>.py \\
    --out-dir <出力> --unity-project <Unity プロジェクト>

例 (4C4D から、人と背景に分けて):
  python run_pipeline.py --exporter 4c4d --c4d-run 4c4d_run.bat --c4d-ckpt <chkpntXXXX.pth> --c4d-scene <データ> \\
    --c4d-split "--c4d-args=--cylinder=cx,cy,cz,ux,uy,uz,半径,高さ --min-height 0.15" \\
    --opacity-threshold 0.3 --main-body 0.15 --out-dir <出力> --unity-project <Unity プロジェクト>
"""

import argparse
import filecmp
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys

from fdgs_lang import tr

HERE = os.path.dirname(os.path.abspath(__file__))


def show(cmd):
    print("\n$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n", flush=True)


def run(cmd, cwd=None):
    show(cmd)
    if cmd[0].lower().endswith(".bat"):   # パスに ( ) や & があっても動くように、全部を引用符で囲む
        cmd = 'cmd /d /s /c "' + " ".join(f'"{c}"' for c in cmd) + '"'
    code = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, PYTHONUTF8="1")).returncode
    if code != 0:
        sys.exit(tr(f"コマンドが失敗しました (exit {code})", f"Command failed (exit {code})"))


def clear_generated(folder, *patterns):
    """中間出力フォルダに残った前回の出力を消す (コマ数が減ったときに混ざらないように)。"""
    for pattern in patterns:
        for path in glob.glob(os.path.join(glob.escape(folder), pattern)):
            os.remove(path)


# ---------------------------------------------------------------- [A] 書き出し
def export_4dgaussians(args):
    if not args.fdgs_repo or not args.model_path:
        sys.exit(tr("--fdgs-repo と --model-path が必要です (または --skip-export)",
                    "--fdgs-repo and --model-path are required (or use --skip-export)"))
    cmd = [sys.executable, "export_perframe_3DGS.py", "--model_path", args.model_path, "--skip_train", "--skip_video"]
    if args.configs:
        cmd += ["--configs", args.configs]
    if args.iteration is not None:
        cmd += ["--iteration", str(args.iteration)]
    run(cmd, cwd=args.fdgs_repo)
    return os.path.join(args.fdgs_repo, args.model_path, "gaussian_pertimestamp")


def export_4c4d(args):
    """戻り値: (人または全体の PLY フォルダ, 背景の PLY または None)"""
    if not args.c4d_ckpt or not args.c4d_scene:
        sys.exit(tr("--exporter 4c4d には --c4d-ckpt と --c4d-scene が必要です",
                    "--exporter 4c4d needs --c4d-ckpt and --c4d-scene"))
    if not os.path.isfile(args.c4d_run):
        sys.exit(tr(f"4C4D 用の bat が見つかりません: {args.c4d_run or '(未指定)'}\n"
                    "4c4d_run.example.bat を 4c4d_run.bat にコピーして書き換え、--c4d-run で指定してください。",
                    f"4C4D bat file not found: {args.c4d_run or '(not set)'}\n"
                    "Copy 4c4d_run.example.bat to 4c4d_run.bat, edit it, and pass it with --c4d-run."))
    out = os.path.abspath(os.path.join(args.out_dir, "split" if args.c4d_split else "frames"))
    ply_dir = os.path.join(out, "dynamic") if args.c4d_split else out
    clear_generated(ply_dir, "time_*.ply")
    cmd = [os.path.abspath(args.c4d_run), "python", os.path.join(HERE, "export_4c4d_frames.py"),
           "--ckpt", os.path.abspath(args.c4d_ckpt), "--scene", os.path.abspath(args.c4d_scene), "--out", out]
    if args.c4d_split:
        cmd.append("--split")
    # posix=False: Windows のパスの \ を消さないため
    cmd += [t.strip('"').strip("'") for t in shlex.split(args.c4d_args, posix=False)]
    run(cmd)
    return ply_dir, (os.path.join(out, "static.ply") if args.c4d_split else None)


# ---------------------------------------------------------------- [A2] [A3] [B]
def make_tool_track(args, ply_dir):
    out = os.path.join(args.out_dir, "tool_track.json")
    run([sys.executable, os.path.join(HERE, "build_tool_track.py"), "--dynamic", ply_dir, "--out", out,
         "--hue", str(args.tool_hue[0]), str(args.tool_hue[1]),
         "--min-sat", str(args.tool_min_sat), "--min-val", str(args.tool_min_val),
         "--smooth", str(args.tool_smooth), "--radius", str(args.tool_radius), "--fps", str(args.fps)])
    return out


def boost_opacity(args, ply_dir):
    scene = args.boost_scene or args.c4d_scene
    if not scene or not args.boost_fgmask:
        sys.exit(tr("--boost-gamma には --boost-fgmask と、カメラのあるフォルダ (--boost-scene か --c4d-scene) が必要です",
                    "--boost-gamma needs --boost-fgmask and a folder with the cameras (--boost-scene or --c4d-scene)"))
    out = os.path.join(args.out_dir, "boost")
    clear_generated(out, "time_*.ply")
    run([sys.executable, os.path.join(HERE, "boost_opacity.py"), "--ply-dir", ply_dir, "--out-dir", out,
         "--scene", scene, "--fgmask", args.boost_fgmask,
         "--gamma", str(args.boost_gamma), "--max-size", str(args.boost_max_size)])
    return out


def build_colliders(args, ply_dir):
    clear_generated(os.path.join(args.out_dir, "meshes"), "frame_*.obj", "frame_*.mtl")
    run([sys.executable, os.path.join(HERE, "build_colliders.py"), "--ply-dir", ply_dir, "--out-dir", args.out_dir,
         "--num-parts", str(args.num_parts), "--opacity-threshold", str(args.opacity_threshold),
         "--fps", str(args.fps), "--max-points", str(args.max_points), "--main-body", str(args.main_body)])


# ---------------------------------------------------------------- [C] Unity
def validate_unity_project(project):
    """プロジェクト直下以外を指定すると Unity が新しいプロジェクトを作ってしまうので、先に止める。"""
    if os.path.isdir(os.path.join(project, "ProjectSettings")):
        return
    hint = ""
    if os.path.basename(os.path.normpath(project)).lower() == "assets":
        hint = tr(f"\n  1 階層深いようです。こちらを指定してください: {os.path.dirname(os.path.normpath(project))}",
                  f"\n  This looks one level too deep. Use: {os.path.dirname(os.path.normpath(project))}")
    sys.exit(tr(f"--unity-project が Unity プロジェクト直下ではありません (ProjectSettings がない): {project}{hint}",
                f"--unity-project is not the root of a Unity project (no ProjectSettings): {project}{hint}"))


def copy_if_changed(src, dst):
    """中身が変わったときだけコピーする。日付は引き継がない (Unity 側が新しい PLY を日付で見分けるため)。"""
    if not (os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False)):
        shutil.copyfile(src, dst)


def check_leftover(folder, names):
    """別のデータの PLY が残っていると一緒に取り込まれるので、止めて知らせる。"""
    if not os.path.isdir(folder):
        return
    extra = [f for f in os.listdir(folder) if f.endswith(".ply") and f not in names]
    if extra:
        sys.exit(tr(f"前に入れた別の PLY が {len(extra)} 個残っています: {folder}\n"
                    "別のサブフォルダを指定するか、このフォルダの PLY を消してから実行してください。",
                    f"{len(extra)} PLY files from an earlier import are still there: {folder}\n"
                    "Use another subfolder, or delete the PLY files in this folder and run again."))


def deploy(args, ply_dir):
    dest = os.path.join(args.unity_project, "Assets", *args.unity_subdir.split("/"))
    dirs = {k: os.path.join(dest, k) for k in ("ply", "meshes", "static")}
    plys = sorted(f for f in os.listdir(ply_dir) if f.endswith(".ply"))
    if not plys:
        sys.exit(tr(f".ply が見つかりません: {ply_dir}", f"No .ply files found: {ply_dir}"))
    check_leftover(dirs["ply"], plys)
    check_leftover(dirs["static"], [os.path.basename(args.static_ply)] if args.static_ply else [])

    os.makedirs(dirs["ply"], exist_ok=True)
    for f in plys:
        copy_if_changed(os.path.join(ply_dir, f), os.path.join(dirs["ply"], f))

    meshes = os.path.join(args.out_dir, "meshes")
    if os.path.isdir(meshes):
        os.makedirs(dirs["meshes"], exist_ok=True)
        for f in sorted(os.listdir(meshes)):
            copy_if_changed(os.path.join(meshes, f), os.path.join(dirs["meshes"], f))
    meta = os.path.join(args.out_dir, "collider_meta.json")
    if os.path.exists(meta):
        copy_if_changed(meta, os.path.join(dest, "collider_meta.json"))

    if args.static_ply:
        os.makedirs(dirs["static"], exist_ok=True)
        copy_if_changed(args.static_ply, os.path.join(dirs["static"], os.path.basename(args.static_ply)))

    track = os.path.join(dest, "tool_track.json")
    if args.tool_track:
        copy_if_changed(args.tool_track, track)
    elif os.path.exists(track):
        print(tr(f"前に入れた道具の軌跡をそのまま使います: {track}", f"Keeping the tool track imported earlier: {track}"))
    print(tr(f"\nUnity へコピーしました: {dest} (PLY {len(plys)} 個)", f"\nCopied to Unity: {dest} ({len(plys)} PLY files)"))


def import_in_unity(args):
    if not args.unity_exe:
        print(tr("Unity を開き、Tools > 4DGS > Window の Import Folder で取り込んでください。",
                 "Open Unity and import it with Tools > 4DGS > Window > Import Folder."))
        return
    # 取り込み側 (FourDGSImporter) は環境変数で設定を受け取る
    env = dict(os.environ, FDGS_IMPORT_SUBDIR=args.unity_subdir, FDGS_IMPORT_FPS=str(args.fps))
    if args.scene:
        env["FDGS_IMPORT_SCENE"] = args.scene
    cmd = [args.unity_exe, "-batchmode", "-quit", "-nographics", "-projectPath", args.unity_project,
           "-executeMethod", "FourDGS.FourDGSImporter.ImportFromCommandLine", "-logFile", "-"]
    show(cmd)
    # Unity のログは長いので、全文はファイルに残し、取り込みの結果とエラーだけ表示する
    log_path = os.path.join(args.out_dir, "unity.log")
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace")
    shown = set()
    with open(log_path, "w", encoding="utf-8") as log:
        for line in proc.stdout:
            log.write(line)
            if re.match(r"\[4DGS\]|.*(error CS\d+|Exception:)|Aborting batchmode", line) and line not in shown:
                shown.add(line)
                print(line.rstrip(), flush=True)
    code = proc.wait()
    print(tr(f"Unity のログ: {log_path}", f"Unity log: {log_path}"))
    if code != 0:
        sys.exit(tr(f"Unity での取り込みが失敗しました (exit {code})", f"The import in Unity failed (exit {code})"))
    print(tr("\nUnity への取り込み完了", "\nImport into Unity finished"))


def parse_args():
    ap = argparse.ArgumentParser(description=tr(__doc__, "Export 4D Gaussian Splatting frames, build colliders and import everything into a Unity project."),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True, help=tr("中間出力フォルダ", "folder for intermediate output"))
    ap.add_argument("--fps", type=float, default=30.0)

    g = ap.add_argument_group(tr("[A] 書き出し", "[A] Export"))
    g.add_argument("--skip-export", action="store_true", help=tr("書き出しを飛ばして --ply-dir を使う",
                                                                 "skip the export and use --ply-dir"))
    g.add_argument("--ply-dir", help=tr("--skip-export のときの PLY フォルダ", "PLY folder for --skip-export"))
    g.add_argument("--exporter", choices=["4dgaussians", "4c4d"], default="4dgaussians")
    g.add_argument("--fdgs-repo", help=tr("4DGaussians のフォルダ", "4DGaussians folder"))
    g.add_argument("--model-path", help=tr("4DGaussians のモデルのフォルダ", "4DGaussians model folder"))
    g.add_argument("--configs", help=tr("4DGaussians の config (例 arguments/dnerf/<name>.py)",
                                        "4DGaussians config (e.g. arguments/dnerf/<name>.py)"))
    g.add_argument("--iteration", type=int)
    g.add_argument("--c4d-run", default="", help=tr("4C4D の環境でコマンドを動かす bat (4c4d_run.example.bat から作る)",
                                                    "bat file that runs a command in the 4C4D environment (made from 4c4d_run.example.bat)"))
    g.add_argument("--c4d-ckpt", help=tr("4C4D の chkpntXXXX.pth", "chkpntXXXX.pth of 4C4D"))
    g.add_argument("--c4d-scene", help=tr("4C4D のデータ (images/・sparse/0)", "4C4D dataset (images/, sparse/0)"))
    g.add_argument("--c4d-split", action="store_true", help=tr("人と背景に分けて書き出す (--c4d-args に --cylinder が必要)",
                                                               "export the person and the background separately (--c4d-args must contain --cylinder)"))
    g.add_argument("--c4d-args", default="", help=tr("export_4c4d_frames.py に足す引数",
                                                     "extra arguments for export_4c4d_frames.py"))

    g = ap.add_argument_group(tr("[A2] 道具の軌跡", "[A2] Tool track"))
    g.add_argument("--tool-from-color", action="store_true", help=tr("道具の色の部分の軸を追って tool_track.json を作る",
                                                                        "follow the axis of the colored part of the tool and make tool_track.json"))
    g.add_argument("--tool-track", help=tr("作ってある tool_track.json を使う", "use an existing tool_track.json"))
    g.add_argument("--tool-hue", type=float, nargs=2, default=[3, 22], help=tr("道具の色相 (OpenCV の 0-180)。既定はオレンジ",
                                                                              "tool hue (OpenCV 0-180), orange by default"))
    g.add_argument("--tool-min-sat", type=float, default=0.7, help=tr("鮮やかさの下限。低いと肌も拾う",
                                                                     "minimum saturation. Low values also pick up skin"))
    g.add_argument("--tool-min-val", type=float, default=0.45, help=tr("明るさの下限", "minimum brightness"))
    g.add_argument("--tool-smooth", type=int, default=7, help=tr("前後何コマでならすか", "number of frames used for smoothing"))
    g.add_argument("--tool-radius", type=float, default=0.0, help=tr("棒の太さ (半径、学習データの単位)。0 なら色の部分の太さから決める",
                                                                    "rod radius (training data units). 0 = from the thickness of the colored part"))

    g = ap.add_argument_group(tr("[A3] 不透明度", "[A3] Opacity"))
    g.add_argument("--boost-gamma", type=float, default=0.0, help=tr("人の中のガウスの不透明度を 1-(1-o)^gamma に強める。0 = しない",
                                                                     "raise the opacity of the Gaussians on the person to 1-(1-o)^gamma. 0 = off"))
    g.add_argument("--boost-max-size", type=float, default=0.15, help=tr("これより大きいガウスは強めない",
                                                                         "do not boost Gaussians larger than this"))
    g.add_argument("--boost-fgmask", help=tr("人のマスク (camXX/frame_NNNNN.png)", "person masks (camXX/frame_NNNNN.png)"))
    g.add_argument("--boost-scene", help=tr("カメラ (sparse/0) のあるフォルダ。省略時は --c4d-scene",
                                            "folder with the cameras (sparse/0). Default: --c4d-scene"))

    g = ap.add_argument_group(tr("[B] 体のコライダー", "[B] Body colliders"))
    g.add_argument("--skip-colliders", action="store_true", help=tr("作らない (中間出力フォルダに前回の分があれば、それを使う)",
                                                                    "do not build them (meshes already in the output folder are used)"))
    g.add_argument("--num-parts", type=int, default=12)
    g.add_argument("--opacity-threshold", type=float, default=0.65)
    g.add_argument("--max-points", type=int, default=8000)
    g.add_argument("--main-body", type=float, default=0.0, metavar="VOXEL",
                   help=tr("この大きさの格子でつながった一番大きいかたまり (人) だけ使う。0 = しない",
                           "use only the largest connected cluster (the person) on a grid of this size. 0 = off"))

    g = ap.add_argument_group("[C] Unity")
    g.add_argument("--skip-deploy", action="store_true")
    g.add_argument("--unity-project", help=tr("Unity プロジェクトのフォルダ", "Unity project folder"))
    g.add_argument("--unity-subdir", default="4DGS/Clip", help=tr("Assets 下のサブフォルダ", "subfolder under Assets"))
    g.add_argument("--unity-exe", help=tr("Unity.exe。指定すると batchmode で取り込みまで行う",
                                          "Unity.exe. If given, the import also runs in batchmode"))
    g.add_argument("--scene", help=tr("取り込み先のシーン (.unity)。4DGS だけ差し替える。省略時は専用シーンを作る",
                                      "scene to import into (.unity). Only the 4DGS is replaced. Default: a new scene of its own"))
    g.add_argument("--static-ply", help=tr("動かない背景の PLY", "PLY of the static background"))
    return ap.parse_args()


def main():
    args = parse_args()
    if args.tool_from_color and args.tool_track:
        sys.exit(tr("--tool-from-color と --tool-track は片方だけ指定してください",
                    "use only one of --tool-from-color and --tool-track"))
    if not args.skip_deploy:
        if not args.unity_project:
            sys.exit(tr("--unity-project が必要です (または --skip-deploy)",
                        "--unity-project is required (or use --skip-deploy)"))
        validate_unity_project(args.unity_project)
    os.makedirs(args.out_dir, exist_ok=True)

    if args.skip_export:
        ply_dir = args.ply_dir
    elif args.exporter == "4c4d":
        ply_dir, static = export_4c4d(args)
        args.static_ply = args.static_ply or static
    else:
        ply_dir = export_4dgaussians(args)
    if not ply_dir or not os.path.isdir(ply_dir):
        sys.exit(tr(f"PLY のフォルダが見つかりません: {ply_dir or '(--ply-dir が未指定)'}",
                    f"PLY folder not found: {ply_dir or '(--ply-dir is not set)'}"))

    if args.tool_from_color:   # 色で選ぶので、不透明度を強める前の PLY から作る
        args.tool_track = make_tool_track(args, ply_dir)
    if args.boost_gamma > 0:
        ply_dir = boost_opacity(args, ply_dir)
    if not args.skip_colliders:
        build_colliders(args, ply_dir)
    if not args.skip_deploy:
        deploy(args, ply_dir)
        import_in_unity(args)
    print(tr("\nパイプライン完了", "\nPipeline finished"))


if __name__ == "__main__":
    main()
