# 4DGS Unity Colliders

[English](README.md) | 日本語

学習済みの 4D Gaussian Splatting（動く 3DGS）を、**当たり判定つきで Unity に取り込む**ツールです。
GUI で入力と出力先を選んで実行すると、コマごとの表示・コライダー・再生の仕組みが入ったシーンができます。

- 入力: コマごとの 3DGS の PLY、[4DGaussians](https://github.com/hustvl/4DGaussians) の学習結果、[4C4D](https://github.com/yangzf-1023/4C4D) の学習結果
- 体のコライダー: コマごとにガウスの集まりを部位に分け、部位ごとの凸包を作る
- 道具（任意）: 道具の色の部分を追い、その軸に棒を置く。棒は別の 3D オブジェクトに差し替えられる

**体のコライダー**（左: Unity での表示、右: そのコマの凸包を重ねたもの）

![体のコライダー](docs/body_colliders.jpg)

**道具の軸に置いた棒**（青い部分を追ったもの。左: Unity での表示、右: 棒を重ねたもの）

![道具の軸に置いた棒](docs/tool_track.jpg)

> **Unity での 3DGS の描画は、Aras Pranckevičius 氏の [UnityGaussianSplatting](https://github.com/aras-p/UnityGaussianSplatting) が行います。**
> このリポジトリには入っていないので、下の手順で別に入れてください。このツールは、それをコマごとに並べて切り替え、4DGS として再生します。

> **今後の更新の予定はありません。** このリポジトリは現状のまま公開しており、新しい版のソフトへの対応も予定していません。質問や不具合の報告にも対応できない可能性が高いです。必要に応じて、自由にフォークして改造してください。

## 必要なもの

| | 確認した版 |
|---|---|
| Windows | 11 |
| Unity | 2022.3.62f3（Built-in Render Pipeline） |
| UnityGaussianSplatting | **1.1.2**（1.1.1 も可。**2.0.0 は未対応**） |
| Python | 3.7（numpy 1.21 / scipy 1.7 / scikit-learn 1.0 / plyfile 0.9 / Pillow 9.5） |

2.0.0 は PLY の読み込み方が変わったため、取り込んでも何も表示されません。エラーにはならず「取り込み完了」と出るので、版に注意してください。

## 準備

**1. Python**

```
pip install numpy scipy scikit-learn plyfile pillow
```

4DGaussians の学習結果から直接取り込む場合は、4DGaussians の Python 環境に入れて、その環境で GUI を起動します。

**2. Unity プロジェクト**

1. Package Manager の「Add package from git URL」で UnityGaussianSplatting 1.1.2 を入れる（PC に [Git](https://git-scm.com/) が必要です）。
   ```
   https://github.com/aras-p/UnityGaussianSplatting.git?path=/package#v1.1.2
   ```
2. Project Settings > Player > Other Settings で「Auto Graphics API for Windows」を外し、**Direct3D12**（または Vulkan）を一番上にする。Direct3D11 では表示されません。Color Space は **Linear**（新しいプロジェクトの標準）のままにしてください。Gamma だと暗く表示されます。
3. このリポジトリの `unity/Assets/4DGS` を、プロジェクトの `Assets/4DGS` にコピーする。

**3. 4C4D を使う場合だけ**

`4c4d_run.example.bat` を `4c4d_run.bat` という名前でコピーし、`EDIT` と書かれた行を自分の環境に合わせます。GUI の「設定」タブでこのファイルを指定します。

## 使い方

Unity を閉じてから、GUI を起動します。

```
python run_pipeline_gui.py
```

1. **設定タブ**: 中間出力フォルダ、Unity プロジェクト、`Assets` 下のサブフォルダを選ぶ。シーンの作成まで自動で行うなら「Unity を batchmode で起動…」にチェックを入れ、`Unity.exe` を選ぶ。
2. **実行タブ**: 入力元を選び、必要なコライダーと後処理にチェックを入れて「実行」。

画面の言語は、右上で日本語と英語を切り替えられます。入力した値は `.gui_settings.json` に保存され、次回も使われます。

- 別のデータを入れるときは、`Assets` 下のサブフォルダを分けてください。前のデータの PLY が残っていると、混ざらないように止まります。
- 「コライダを作成」のチェックを外すとコライダーは作り直されません。中間出力フォルダに前回の分があれば、それを使います。
- Unity での取り込みの全ログは、中間出力フォルダの `unity.log` に残ります。

### 入力元

| 入力元 | 指定するもの |
|---|---|
| 書き出し済み PLY | `time_00000.ply`, `time_00001.ply` … のフォルダ |
| 4DGS | 4DGaussians のフォルダ、モデルのフォルダ、config |
| 4C4D | `chkpntXXXX.pth` と、学習に使ったデータ（`images/`・`sparse/0`） |

- 4DGS: 4DGaussians の `export_perframe_3DGS.py` を呼びます。このスクリプトが書き出すのは**テスト用カメラの時刻だけ**です。multipleview 形式のデータでは全部のコマがそろわないので、自分で全コマの PLY を書き出し、「書き出し済み PLY」を使ってください。
- 4C4D: 「人と背景に分ける」を使うときは、人を囲む円柱を「書き出しの追加の引数」に指定します（必須）。分けないならチェックを外します。
  ```
  --cylinder=cx,cy,cz,ux,uy,uz,半径,高さ --min-height 0.15
  ```
  `c` は床の中心、`u` は上向きの方向、単位は学習データの座標です。カメラは COLMAP のテキスト形式（PINHOLE / SIMPLE_PINHOLE）、画像名は `camXX_YYYY.png` を前提にしています。

### 主な設定

| 設定 | 意味 |
|---|---|
| 分割数 | 体をいくつの部位（凸包）に分けるか |
| 不透明度しきい値 | これより薄いガウスはコライダーに使わない |
| もやよけ | つながった一番大きいかたまり（人）だけを使う。周りのもやにコライダーが付くときに使う |
| 最大点数 | 1 コマあたり、部位に分けるときに使う点の上限 |
| 道具の色・拾う色 | 追う部分の色。道具の全体でなくてよいが、道具の軸に沿って細長い部分がよい。肌や服と近い色だと、うまく選べない |
| 棒の太さ | 0 なら、色の部分の太さから決める |
| 人の不透明度を強める | 黒い背景の前で撮った人が透けるときに使う。人のマスク `camXX/frame_NNNNN.png`（1 始まり）が必要 |

4C4D では、不透明度しきい値 0.3・もやよけ 0.15 から試すのがおすすめです（4C4D を選ぶと自動で入ります）。もやよけの値は座標の単位なので、データの大きさに合わせて変えてください。

### コマンドで使う

GUI は `run_pipeline.py` を呼んでいるだけなので、コマンドでも同じことができます。実行した内容は GUI のログの先頭に出ます。

```
python run_pipeline.py --skip-export --ply-dir <PLY のフォルダ> --out-dir <出力> --unity-project <Unity プロジェクト> --unity-subdir 4DGS/Clip --unity-exe <Unity.exe>
```

ログの言語は OS に合わせて決まります。変えるときは、環境変数 `FDGS_LANG` を `ja` か `en` にします。Unity の画面の言語は、Tools > 4DGS > Window で選びます。

## Unity での使い方

batchmode で取り込むと、`Assets/4DGS/Clip/Clip.unity`（サブフォルダの名前による）ができます。batchmode を使わないときは、Unity を開いてメニューの **Tools > 4DGS > Window** から「Import Folder」を押します。

```
4DGS_Clip                  GaussianSplatSequencer（再生）、SplatToolTrack（道具の軌跡があるとき）
├─ Tool                    道具の軸に沿って動く（道具の軌跡があるとき）
│  └─ Rod                  棒。別の 3D オブジェクトに差し替えられる
├─ Frames
│  ├─ Frame_00000          そのコマの 3DGS
│  │  └─ Colliders         部位ごとの凸包（convex・Is Trigger の MeshCollider）
│  └─ …
└─ Background              動かない背景（背景の PLY があるとき）
```

- **向きと大きさ**: 学習データの座標のまま入るので、上下が逆になることがあります。`4DGS_Clip` を回転・拡大して合わせてください。
- **カメラとライト**: 専用シーンは空のシーンなので、カメラなどは自分で足します。作り直すと専用シーンは上書きされるので、手を加えるときは別のシーンを「作業シーン」に指定してください。4DGS だけが差し替わり、向きや大きさも引き継がれます。
- **コライダーがずれる**: Tools > 4DGS > Window で軸の反転を変え、「Relink」を押します。

体のコライダーは Trigger なので、当たりは `OnTriggerEnter` で受け取ります。道具の当たりは `SplatToolTrack` の `Hit` イベントで受け取ります（相手は、動く `Rigidbody` の付いた物）。

### 棒を別の 3D オブジェクトに変える

1. `Tool` の下に好きな 3D オブジェクトを置き、`Rod` を消す（または隠す）。
2. 編集中は先頭のコマの位置に止まっているので、それに合わせて位置・向き・大きさを決める。`Tool` の原点は色の部分の真ん中、+Y が先端の向き（人から遠い側）。

- 当たりは、3D オブジェクトの形ではなく、棒の線と太さで調べます。色の部分より長い道具は、`SplatToolTrack` の `Extend Grip`・`Extend Tip`（色の部分の長さの何倍延ばすか）と `Radius Scale` で合わせてください。
- 色から分かるのは軸だけです。軸まわりの回転（ラケットの面の向きなど）は追いません。
- 4DGS に道具が写っていないコマは追えないので、前後から補間します。5 コマ以上続くと、ログに注意が出ます。速く動く細い道具は、学習結果で消えやすいです。
- 取り込み直しても置いた物を残すには、別のシーンを「作業シーン」に指定してください。

### 当たりを受け取る例

```csharp
using FourDGS;
using UnityEngine;

public class HitExample : MonoBehaviour
{
    public SplatToolTrack tool;

    void OnEnable()  { tool.Hit += OnHit; }
    void OnDisable() { tool.Hit -= OnHit; }

    // 触れている間、物理ステップごとに呼ばれる
    void OnHit(Collider other, Vector3 point, Vector3 toolVelocity)
    {
        other.attachedRigidbody.velocity = toolVelocity;
    }
}
```

## ファイル

| ファイル | 役割 |
|---|---|
| `run_pipeline_gui.py` | GUI |
| `run_pipeline.py` | 全工程をまとめて動かす |
| `export_4c4d_frames.py` | 4C4D の学習結果をコマごとの PLY にする |
| `build_colliders.py` | 体のコライダーを作る |
| `build_tool_track.py` | 道具の色の部分の軸を追い、軌跡（`tool_track.json`）を作る |
| `boost_opacity.py` | 人の不透明度を強める |
| `colmap_io.py` | COLMAP のカメラを読む |
| `fdgs_lang.py` | 表示の言語（日本語 / 英語） |
| `4c4d_run.example.bat` | 4C4D の環境で動かすための bat のひな形 |
| `unity/Assets/4DGS/` | Unity 側の取り込みと再生 |

## 作成について

このツールは、[Claude Code](https://claude.com/claude-code)（Anthropic の AI コーディングツール）を使って作成しました。

## ライセンス

このリポジトリのプログラムは [MIT ライセンス](LICENSE)です。`docs/` の画像、下に挙げるソフト、学習した PLY は対象外です。

## 使っているソフトと利用条件

どれもこのリポジトリには含まれていません。利用条件は、それぞれの配布元で確かめてください。

- [UnityGaussianSplatting](https://github.com/aras-p/UnityGaussianSplatting)（MIT）: Unity での描画と、PLY からアセットへの変換
- [4DGaussians](https://github.com/hustvl/4DGaussians) / [4C4D](https://github.com/yangzf-1023/4C4D): 学習

**学習した PLY の扱いに注意してください。** 4DGaussians や 4C4D は、Inria の [3D Gaussian Splatting](https://github.com/graphdeco-inria/gaussian-splatting) のコードを一部使っています。このコードは研究・評価用で、商用利用には許可が必要です。

## 画像に使ったデータ

画像は、公開されているデータを自分たちで学習した結果です。データはこのリポジトリに含まれていません。

- 体のコライダー: [D-NeRF](https://github.com/albertpumarola/D-NeRF) の standup（Pumarola ら、CVPR 2021）
- 道具の軸に置いた棒: [CMU Panoptic Studio](http://domedb.perception.cs.cmu.edu/) の softball（Joo ら）。[Dynamic 3D Gaussians](https://github.com/JonathonLuiten/Dynamic3DGaussians)（Luiten ら）が整えたデータを使用。非商用の研究目的に限って使えるデータです
