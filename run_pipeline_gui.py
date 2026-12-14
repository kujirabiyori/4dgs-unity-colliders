#!/usr/bin/env python3
"""
run_pipeline.py を画面から操作する。

選んだ入力元とチェックに合わせて、使う欄だけを出す。入力した値は .gui_settings.json に保存する。
"""

import colorsys
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from fdgs_lang import get_lang, set_lang, tr

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.join(HERE, "run_pipeline.py")
SETTINGS = os.path.join(HERE, ".gui_settings.json")

FIELDS = {
    "lang": "",   # 空 = OS の言語
    "fdgs_repo": "", "model_path": "", "configs": "", "ply_dir": "",
    "out_dir": "", "unity_project": "", "unity_subdir": "4DGS/Clip",
    "unity_exe": "", "work_scene": "", "run_unity": "0",
    "num_parts": "12", "opacity": "0.65", "fps": "30", "max_points": "8000", "main_body": "0",
    "mode": "ply",
    "c4d_run": "", "c4d_ckpt": "", "c4d_scene": "", "c4d_split": "1", "c4d_args": "",
    "static_ply": "",
    # チェックは "1" / "0"
    "make_colliders": "1", "parts": "1",
    "tool_from_color": "0", "tool_track": "",
    "tool_color": "#f27318", "tool_level": "2", "tool_smooth": "7", "tool_radius": "0",
    "boost": "0", "boost_gamma": "3", "boost_max_size": "0.15", "boost_fgmask": "", "boost_scene": "",
}

# 選んだ道具の色から、色相 (OpenCV の 0-180) でこの幅まで拾う
HUE_HALF = 10
# 拾う色の範囲 -> (鮮やかさの下限, 明るさの下限)。3 以上は肌も拾うことがある
TOOL_LEVELS = {1: (0.8, 0.6), 2: (0.7, 0.45), 3: (0.55, 0.35), 4: (0.45, 0.25), 5: (0.3, 0.15)}

LANGS = [("日本語", "ja"), ("English", "en")]


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            saved = json.load(f)
    except Exception:
        saved = {}
    return {**FIELDS, **{k: v for k, v in saved.items() if k in FIELDS}}


def save_settings(values):
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(values, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def hue_range(hex_color):
    """#rrggbb -> (lo, hi) の色相 (OpenCV 0-180)。180 をまたぐときは lo > hi"""
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h = colorsys.rgb_to_hsv(r, g, b)[0] * 180
    return int(round(h - HUE_HALF)) % 180, int(round(h + HUE_HALF)) % 180


class App:
    def __init__(self, root):
        self.root = root
        self.vars = {k: tk.StringVar(value=v) for k, v in load_settings().items()}
        self.proc = None     # 実行中の子プロセス
        self.pad = dict(padx=6, pady=3)
        if self.vars["lang"].get():
            set_lang(self.vars["lang"].get())
        self.vars["lang"].set(get_lang())
        self._build()
        for k in ("out_dir", "unity_project", "unity_subdir", "run_unity"):
            self.vars[k].trace_add("write", lambda *_: self._update_summary())

    # ---------------------------------------------------------------- 画面
    def _build(self):
        root = self.root
        root.title("4DGS Unity Colliders")
        self.rows = {}       # key -> その欄の行

        top = tk.Frame(root)
        top.grid(row=0, column=0, sticky="we", **self.pad)
        self.lang_btns = [tk.Radiobutton(top, text=text, value=val, variable=self.vars["lang"], command=self._change_lang)
                          for text, val in LANGS]
        for b in reversed(self.lang_btns):
            b.pack(side="right")

        nb = ttk.Notebook(root)
        nb.grid(row=1, column=0, sticky="nwe", **self.pad)
        run_tab, set_tab = tk.Frame(nb), tk.Frame(nb)
        nb.add(run_tab, text=tr("実行", "Run"))
        nb.add(set_tab, text=tr("設定", "Settings"))
        self._build_run_tab(run_tab)
        self._build_settings_tab(set_tab)
        root.grid_columnconfigure(0, weight=1)

        self.summary = tk.Label(root, anchor="w", justify="left", fg="#444")
        self.summary.grid(row=2, column=0, sticky="we", padx=10)

        btns = tk.Frame(root)
        btns.grid(row=3, column=0, sticky="we", **self.pad)
        self.run_btn = tk.Button(btns, text=tr("実行", "Run"), height=2, command=self.run)
        self.run_btn.pack(side="left", fill="x", expand=True)
        self.stop_btn = tk.Button(btns, text=tr("中止", "Stop"), height=2, command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", fill="x", expand=True)

        self.progress = ttk.Progressbar(root, mode="determinate")
        self.progress.grid(row=4, column=0, sticky="we", **self.pad)

        self.log = scrolledtext.ScrolledText(root, height=14, width=90)
        self.log.grid(row=5, column=0, sticky="nsew", **self.pad)
        root.grid_rowconfigure(5, weight=1)
        self.refresh()

    def _change_lang(self):
        """言語を変えて画面を作り直す (入力した値とログは残す)。"""
        set_lang(self.vars["lang"].get())
        save_settings({**load_settings(), "lang": self.vars["lang"].get()})
        log = self.log.get("1.0", "end-1c")
        for w in self.root.winfo_children():
            w.destroy()
        self._build()
        self._append(log)

    def _build_run_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_columnconfigure(1, weight=1)
        left, right = tk.Frame(tab), tk.Frame(tab)
        left.grid(row=0, column=0, sticky="nwe")
        right.grid(row=0, column=1, sticky="nwe")
        left.grid_columnconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)

        src = tk.LabelFrame(left, text=tr("入力", "Input"))
        src.grid(row=0, column=0, sticky="we", **self.pad)
        src.grid_columnconfigure(0, weight=1)
        r = 0
        f = tk.Frame(src)
        f.grid(row=r, column=0, sticky="w", **self.pad)
        tk.Label(f, text=tr("入力元:", "Source:")).pack(side="left")
        for text, val in ((tr("書き出し済み PLY", "Exported PLY"), "ply"), ("4DGS", "4dgs"), ("4C4D", "4c4d")):
            tk.Radiobutton(f, text=text, value=val, variable=self.vars["mode"],
                           command=self.refresh).pack(side="left", padx=4)
        r += 1
        r = self._path_row(src, r, tr("PLY フォルダ (time_XXXXX.ply)", "PLY folder (time_XXXXX.ply)"), "ply_dir", "dir")
        r = self._path_row(src, r, tr("4DGaussians リポジトリ", "4DGaussians repository"), "fdgs_repo", "dir")
        r = self._path_row(src, r, tr("モデル (-m) パス", "Model folder (-m)"), "model_path", "dir")
        r = self._path_row(src, r, tr("configs (例 arguments/dnerf/<name>.py)", "configs (e.g. arguments/dnerf/<name>.py)"), "configs", None)
        r = self._path_row(src, r, tr("チェックポイント (chkpntXXXX.pth)", "Checkpoint (chkpntXXXX.pth)"), "c4d_ckpt", "file")
        r = self._path_row(src, r, tr("データ (images/・sparse/0)", "Dataset (images/, sparse/0)"), "c4d_scene", "dir")
        r = self._check_row(src, r, tr("人と背景に分ける", "Split into person and background"), "c4d_split")
        r = self._path_row(src, r, tr("書き出しの追加の引数 (円柱・マスクなど)", "Extra export arguments (cylinder etc.)"), "c4d_args", None)
        r = self._path_row(src, r, tr("背景の PLY (動かない部分。任意)", "Background PLY (static, optional)"), "static_ply", "file")
        r = self._params_row(src, r, "fps", [("FPS", "fps", 6)], indent=6)

        col = tk.LabelFrame(right, text=tr("コライダ作成", "Colliders"))
        col.grid(row=0, column=0, sticky="we", **self.pad)
        col.grid_columnconfigure(0, weight=1)
        r = 0
        r = self._check_row(col, r, tr("コライダを作成", "Build colliders"), "make_colliders")
        r = self._check_row(col, r, tr("体の部位の凸包 (色の指定なし。ガウスの集まりを部位に分ける)",
                                       "Convex hulls of body parts (no color needed)"), "parts", indent=24)
        r = self._params_row(col, r, "parts_params", [(tr("分割数", "Parts"), "num_parts", 5), (tr("不透明度しきい値", "Opacity threshold"), "opacity", 6),
                                                      (tr("最大点数", "Max points"), "max_points", 7)])
        r = self._params_row(col, r, "body_params", [(tr("もやよけ: 人のかたまりだけ使う (つながりを見る格子の大きさ、0 = しない)",
                                                         "Haze filter: keep only the person cluster (grid size, 0 = off)"), "main_body", 6)])
        self.parts_hint = tk.Label(col, text=tr("4C4D は不透明度しきい値 0.3・もやよけ 0.15 がおすすめ (4C4D を選ぶと入る)",
                                                "For 4C4D, opacity 0.3 and haze filter 0.15 work well (set when you choose 4C4D)"), fg="#555", anchor="w")
        self.parts_hint.grid(row=r, column=0, sticky="w", padx=(48, 4))
        self.rows["parts_hint"] = self.parts_hint
        r += 1
        r = self._check_row(col, r, tr("道具の色を追って、その軸に棒を置く",
                                       "Follow the tool color and place a rod on its axis"),
                            "tool_from_color", indent=24)
        r = self._color_row(col, r)
        r = self._level_row(col, r)
        r = self._params_row(col, r, "tool_params", [(tr("軌跡のぶれ取り (前後のコマ数)", "Smoothing (frames)"), "tool_smooth", 4),
                                                     (tr("棒の太さ (半径、0 = 自動)", "Rod radius (0 = auto)"), "tool_radius", 7)])
        r = self._path_row(col, r, tr("作ってある道具の軌跡 (tool_track.json)", "Existing tool track (tool_track.json)"), "tool_track", "file", indent=24)

        post = tk.LabelFrame(right, text=tr("後処理", "Post-processing"))
        post.grid(row=1, column=0, sticky="we", **self.pad)
        post.grid_columnconfigure(0, weight=1)
        r = 0
        r = self._check_row(post, r, tr("人の不透明度を強める", "Boost the opacity of the person"), "boost")
        r = self._params_row(post, r, "boost_params", [(tr("強さ (gamma)", "Strength (gamma)"), "boost_gamma", 5),
                                                       (tr("強める最大の大きさ", "Max size to boost"), "boost_max_size", 6)])
        r = self._path_row(post, r, tr("人のマスク (fgmask)", "Person masks (fgmask)"), "boost_fgmask", "dir", indent=24)
        r = self._path_row(post, r, tr("カメラのデータ (sparse/0 のあるフォルダ)", "Camera data (folder with sparse/0)"), "boost_scene", "dir", indent=24)

    def _build_settings_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        out = tk.LabelFrame(tab, text=tr("出力と Unity", "Output and Unity"))
        out.grid(row=0, column=0, sticky="we", **self.pad)
        out.grid_columnconfigure(0, weight=1)
        r = 0
        r = self._path_row(out, r, tr("中間出力フォルダ (out-dir)", "Intermediate output folder (out-dir)"), "out_dir", "dir")
        r = self._path_row(out, r, tr("Unity プロジェクト (空 = Unity へ入れない)", "Unity project (empty = do not import)"), "unity_project", "dir")
        r = self._path_row(out, r, tr("Assets 下サブフォルダ", "Subfolder under Assets"), "unity_subdir", None)
        r = self._check_row(out, r, tr("Unity を batchmode で起動してシーン保存まで行う", "Start Unity in batchmode and save the scene"), "run_unity")
        r = self._path_row(out, r, "Unity.exe", "unity_exe", "file", indent=24)
        r = self._path_row(out, r, tr("作業シーン (.unity。空 = 専用シーン)", "Target scene (.unity, empty = new one)"), "work_scene", "file", indent=24)
        c4d = tk.LabelFrame(tab, text="4C4D")
        c4d.grid(row=1, column=0, sticky="we", **self.pad)
        c4d.grid_columnconfigure(0, weight=1)
        self._path_row(c4d, 0, tr("4C4D 用の bat (4c4d_run.bat)", "4C4D bat file (4c4d_run.bat)"), "c4d_run", "file")

    def _row(self, parent, r, key, indent=6):
        f = tk.Frame(parent)
        f.grid(row=r, column=0, sticky="we", padx=(indent, 6), pady=2)
        self.rows[key] = f
        return f

    def _path_row(self, parent, r, text, key, pick, indent=6):
        """ラベル + 入力欄。pick = "dir" / "file" なら選択ボタンも付ける"""
        f = self._row(parent, r, key, indent)
        f.grid_columnconfigure(1, weight=1)
        tk.Label(f, text=text, width=34, anchor="w").grid(row=0, column=0, sticky="w")
        tk.Entry(f, textvariable=self.vars[key], width=50).grid(row=0, column=1, sticky="we", padx=4)
        if pick:
            cmd = (lambda: self._pick_dir(key)) if pick == "dir" else (lambda: self._pick_file(key))
            tk.Button(f, text=tr("選択", "Browse"), command=cmd).grid(row=0, column=2)
        return r + 1

    def _check_row(self, parent, r, text, key, indent=6):
        f = self._row(parent, r, key, indent)
        tk.Checkbutton(f, text=text, variable=self.vars[key], onvalue="1", offvalue="0",
                       command=self.refresh).pack(side="left")
        return r + 1

    def _params_row(self, parent, r, key, items, indent=48):
        """小さい入力欄を横に並べる。items = [(ラベル, 値の key, 幅)]"""
        f = self._row(parent, r, key, indent)
        for label, k, width in items:
            tk.Label(f, text=label).pack(side="left", padx=(0, 2))
            tk.Entry(f, textvariable=self.vars[k], width=width).pack(side="left", padx=(0, 12))
        return r + 1

    def _color_row(self, parent, r):
        f = self._row(parent, r, "tool_color", 48)
        tk.Label(f, text=tr("道具の色", "Tool color")).pack(side="left")
        self.swatch = tk.Label(f, width=4, relief="sunken")
        self.swatch.pack(side="left", padx=6)
        tk.Button(f, text=tr("色を選ぶ", "Choose"), command=self._pick_color).pack(side="left")
        self.hue_text = tk.Label(f, fg="#555")
        self.hue_text.pack(side="left", padx=8)
        self._update_color()
        return r + 1

    def _level_row(self, parent, r):
        f = self._row(parent, r, "tool_level", 48)
        tk.Label(f, text=tr("拾う色: くっきりした色だけ", "Range: vivid only")).pack(side="left")
        self.level_var = tk.IntVar(value=int(self.vars["tool_level"].get() or 2))
        tk.Scale(f, from_=1, to=5, orient="horizontal", showvalue=False, length=120,
                 variable=self.level_var, command=lambda _v: self._update_level()).pack(side="left", padx=4)
        tk.Label(f, text=tr("くすんだ・暗い色も", "dull / dark too")).pack(side="left")
        self.level_text = tk.Label(f, fg="#555")
        self.level_text.pack(side="left", padx=8)
        self._update_level()
        return r + 1

    # ---------------------------------------------------------------- 動き
    def _on(self, key):
        return self.vars[key].get() == "1"

    def _show(self, key, visible):
        f = self.rows[key]
        if visible:
            f.grid()
        else:
            f.grid_remove()

    def _pick_dir(self, key):
        d = filedialog.askdirectory(initialdir=self.vars[key].get() or HERE)
        if d:
            self.vars[key].set(d)

    def _pick_file(self, key):
        f = filedialog.askopenfilename(initialdir=os.path.dirname(self.vars[key].get()) or HERE)
        if f:
            self.vars[key].set(f)

    def _pick_color(self):
        _, hex_color = colorchooser.askcolor(color=self.vars["tool_color"].get(), title=tr("道具の色", "Tool color"))
        if hex_color:
            self.vars["tool_color"].set(hex_color)
            self._update_color()

    def _update_color(self):
        c = self.vars["tool_color"].get()
        try:
            lo, hi = hue_range(c)
        except Exception:
            c = FIELDS["tool_color"]
            self.vars["tool_color"].set(c)
            lo, hi = hue_range(c)
        self.swatch.config(bg=c)
        self.hue_text.config(text=tr(f"(色相 {lo}〜{hi}、0-180)", f"(hue {lo}-{hi} of 0-180)"))

    def _update_level(self):
        lv = int(self.level_var.get())
        self.vars["tool_level"].set(str(lv))
        s, v = TOOL_LEVELS[lv]
        self.level_text.config(text=tr(f"(鮮やかさ {s} 以上・明るさ {v} 以上)", f"(saturation ≥ {s}, brightness ≥ {v})"))

    def _update_summary(self):
        v = {k: self.vars[k].get().strip() for k in ("out_dir", "unity_project", "unity_subdir")}
        out = v["out_dir"] or tr("(未設定)", "(not set)")
        if v["unity_project"]:
            unity = f"{os.path.basename(os.path.normpath(v['unity_project']))}/Assets/{v['unity_subdir']}"
            if self._on("run_unity"):
                unity += tr("  (batchmode でシーン保存まで)", "  (import and save the scene)")
            else:
                unity += tr("  (コピーだけ)", "  (copy only)")
        else:
            unity = tr("入れない", "not used")
        self.summary.config(text=tr(f"出力: {out}    Unity: {unity}    ← 設定タブで変更",
                                    f"Output: {out}    Unity: {unity}    (change in the Settings tab)"))

    def refresh(self):
        """選んだ入力元・チェックに合わせて、使う欄だけ出す (値は消さない)。"""
        mode = self.vars["mode"].get()

        # 4C4D を選んだら、既定のままの値だけおすすめ値に変える (戻したら既定へ)
        prev = getattr(self, "_last_mode", mode)
        if prev != mode:
            if mode == "4c4d":
                if self.vars["opacity"].get() == FIELDS["opacity"]: self.vars["opacity"].set("0.3")
                if self.vars["main_body"].get() == FIELDS["main_body"]: self.vars["main_body"].set("0.15")
            elif prev == "4c4d":
                if self.vars["opacity"].get() == "0.3": self.vars["opacity"].set(FIELDS["opacity"])
                if self.vars["main_body"].get() == "0.15": self.vars["main_body"].set(FIELDS["main_body"])
        self._last_mode = mode
        self._show("ply_dir", mode == "ply")
        for k in ("fdgs_repo", "model_path", "configs"):
            self._show(k, mode == "4dgs")
        for k in ("c4d_ckpt", "c4d_scene", "c4d_split", "c4d_args"):
            self._show(k, mode == "4c4d")
        # 人と背景に分けるときは、背景の PLY も自動で作られる
        self._show("static_ply", not (mode == "4c4d" and self._on("c4d_split")))

        make = self._on("make_colliders")
        tool = self._on("tool_from_color")
        self._show("parts", make)
        self._show("parts_params", make and self._on("parts"))
        self._show("body_params", make and self._on("parts"))
        self._show("parts_hint", make and self._on("parts"))
        self._show("tool_from_color", make)
        for k in ("tool_color", "tool_level", "tool_params"):
            self._show(k, make and tool)
        self._show("tool_track", make and not tool)

        boost = self._on("boost")
        for k in ("boost_params", "boost_fgmask", "boost_scene"):
            self._show(k, boost)

        batch = self._on("run_unity")
        self._show("unity_exe", batch)
        self._show("work_scene", batch)
        self._update_summary()

    # ---------------------------------------------------------------- コマンド
    def build_command(self):
        v = {k: self.vars[k].get().strip() for k in self.vars}
        cmd = [sys.executable, PIPELINE]
        mode = v["mode"]
        if mode == "ply":
            cmd.append("--skip-export")
            if not v["ply_dir"]:
                raise ValueError(tr("PLY フォルダを指定してください。", "Set the PLY folder."))
            cmd += ["--ply-dir", v["ply_dir"]]
        elif mode == "4c4d":
            if not (v["c4d_ckpt"] and v["c4d_scene"]):
                raise ValueError(tr("4C4D のチェックポイントとデータを指定してください。", "Set the 4C4D checkpoint and dataset."))
            if not os.path.isfile(v["c4d_run"]):
                raise ValueError(tr(f"4C4D 用の bat が見つかりません (設定タブ): {v['c4d_run'] or '(未設定)'}\n"
                                    "4c4d_run.example.bat を 4c4d_run.bat にコピーして書き換え、それを指定してください。",
                                    f"4C4D bat file not found (Settings tab): {v['c4d_run'] or '(not set)'}\n"
                                    "Copy 4c4d_run.example.bat to 4c4d_run.bat, edit it, and choose that file."))
            cmd += ["--exporter", "4c4d", "--c4d-ckpt", v["c4d_ckpt"], "--c4d-scene", v["c4d_scene"],
                    "--c4d-run", v["c4d_run"]]
            if v["c4d_split"] == "1":
                if "--cylinder" not in v["c4d_args"]:
                    raise ValueError(tr("人と背景に分けるには、書き出しの追加の引数に人を囲む円柱が必要です:\n"
                                        "--cylinder=cx,cy,cz,ux,uy,uz,半径,高さ",
                                        "To split the person from the background, add the cylinder around the person to the extra export arguments:\n"
                                        "--cylinder=cx,cy,cz,ux,uy,uz,radius,height"))
                cmd.append("--c4d-split")
            if v["c4d_args"]:
                # 値が "-" で始まるので "=" でつないで渡す
                cmd.append("--c4d-args=" + v["c4d_args"])
        else:
            if not (v["fdgs_repo"] and v["model_path"]):
                raise ValueError(tr("4DGaussians リポジトリとモデルパスを指定してください。",
                                    "Set the 4DGaussians repository and the model folder."))
            cmd += ["--fdgs-repo", v["fdgs_repo"], "--model-path", v["model_path"]]
            if v["configs"]:
                cmd += ["--configs", v["configs"]]
        if v["static_ply"] and not (mode == "4c4d" and v["c4d_split"] == "1"):
            cmd += ["--static-ply", v["static_ply"]]

        make = v["make_colliders"] == "1"
        if not (make and v["parts"] == "1"):
            cmd.append("--skip-colliders")
        if make and v["tool_from_color"] == "1":
            lo, hi = hue_range(v["tool_color"])
            s, val = TOOL_LEVELS[int(v["tool_level"] or 2)]
            cmd += ["--tool-from-color", "--tool-hue", str(lo), str(hi), "--tool-min-sat", str(s),
                    "--tool-min-val", str(val), "--tool-smooth", v["tool_smooth"] or "7",
                    "--tool-radius", v["tool_radius"] or "0"]
        elif make and v["tool_track"]:
            cmd += ["--tool-track", v["tool_track"]]

        if v["boost"] == "1":
            if not v["boost_fgmask"]:
                raise ValueError(tr("不透明度を強めるには人のマスク (fgmask) を指定してください。",
                                    "Boosting the opacity needs the person masks (fgmask)."))
            if not v["boost_scene"] and mode != "4c4d":
                raise ValueError(tr("不透明度を強めるにはカメラのデータ (sparse/0 のあるフォルダ) を指定してください。",
                                    "Boosting the opacity needs the camera data (folder with sparse/0)."))
            cmd += ["--boost-gamma", v["boost_gamma"], "--boost-max-size", v["boost_max_size"],
                    "--boost-fgmask", v["boost_fgmask"]]
            if v["boost_scene"]:
                cmd += ["--boost-scene", v["boost_scene"]]

        if not v["out_dir"]:
            raise ValueError(tr("中間出力フォルダ (out-dir) を設定タブで指定してください。",
                                "Set the intermediate output folder (out-dir) in the Settings tab."))
        cmd += ["--out-dir", v["out_dir"]]
        if v["unity_project"]:
            project = os.path.normpath(v["unity_project"])
            if not os.path.isdir(os.path.join(project, "ProjectSettings")):
                raise ValueError(tr("Unity プロジェクトのフォルダが正しくありません (設定タブ)。\n"
                                    "ProjectSettings フォルダがある場所を指定してください。",
                                    "This is not a Unity project folder (Settings tab).\n"
                                    "Choose the folder that contains ProjectSettings."))
            cmd += ["--unity-project", project, "--unity-subdir", v["unity_subdir"]]
            if v["run_unity"] == "1":
                if not os.path.isfile(v["unity_exe"]):
                    raise ValueError(tr("Unity.exe が見つかりません (設定タブ)。", "Unity.exe not found (Settings tab)."))
                cmd += ["--unity-exe", v["unity_exe"]]
                if v["work_scene"]:
                    cmd += ["--scene", v["work_scene"]]
        else:
            cmd.append("--skip-deploy")
        cmd += ["--num-parts", v["num_parts"], "--opacity-threshold", v["opacity"],
                "--fps", v["fps"], "--max-points", v["max_points"], "--main-body", v["main_body"] or "0"]
        return cmd, v

    def run(self):
        if self.proc is not None:
            return
        try:
            cmd, values = self.build_command()
        except ValueError as e:
            messagebox.showerror(tr("入力エラー", "Input error"), str(e))
            return
        save_settings(values)
        self._set_running(True)
        self.progress.config(mode="indeterminate")
        self.progress.start(12)
        self.log.delete("1.0", tk.END)
        self._append("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n\n")
        threading.Thread(target=self._worker, args=(cmd,), daemon=True).start()

    def stop(self):
        """子プロセス (書き出し・Unity) ごと止める。"""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        self._append(tr("\n[中止] プロセスを終了します...\n", "\n[Stop] Ending the process...\n"))
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass

    def _worker(self, cmd):
        try:
            # 日本語が文字化けしないよう、子プロセスの出力を UTF-8 にする
            env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", env=env)
            self.proc = proc
            for line in proc.stdout:
                self._append(line)
            code = proc.wait()
            self._append(tr(f"\n=== 終了コード {code} ===\n", f"\n=== Exit code {code} ===\n"))
        except Exception as e:
            self._append(tr(f"\n[エラー] {e}\n", f"\n[Error] {e}\n"))
        finally:
            self.proc = None
            self.root.after(0, self._on_finish)

    def _set_running(self, running):
        self.stop_btn.config(state="normal" if running else "disabled")
        for b in [self.run_btn] + self.lang_btns:
            b.config(state="disabled" if running else "normal")

    def _on_finish(self):
        self._set_running(False)
        self.progress.stop()
        self.progress.config(mode="determinate")
        self.progress["value"] = 0

    def _append(self, text):
        self.root.after(0, lambda: (self.log.insert(tk.END, text), self.log.see(tk.END)))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
