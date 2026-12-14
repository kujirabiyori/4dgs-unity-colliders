# 4DGS Unity Colliders

English | [日本語](README.ja.md)

A tool that **imports trained 4D Gaussian Splatting (moving 3DGS) into Unity with colliders**.
Choose the input and the output in the GUI and press Run. You get a scene with the 3DGS of every frame, its colliders and a player.

- Input: per-frame 3DGS PLY files, models trained with [4DGaussians](https://github.com/hustvl/4DGaussians), or models trained with [4C4D](https://github.com/yangzf-1023/4C4D)
- Body colliders: the Gaussians of each frame are split into body parts, with one convex hull per part
- Tool (optional): follows the colored part of a tool and places a rod on its axis. You can replace the rod with your own 3D object

**Body colliders** (left: 3DGS in Unity, right: with the convex hulls of that frame drawn on top)

![Body colliders](docs/body_colliders.jpg)

**Rod on the axis of a tool** (following the blue part. Left: 3DGS in Unity, right: with the rod drawn on top)

![Rod on the axis of a tool](docs/tool_track.jpg)

> **The 3DGS rendering in Unity is done by [UnityGaussianSplatting](https://github.com/aras-p/UnityGaussianSplatting) by Aras Pranckevičius.**
> It is not included here. Install it separately as described below. This tool lines up one 3DGS per frame and switches between them to play them as 4DGS.

> **No updates are planned.** This repository is published as is, and there are no plans to support newer versions of the software it depends on. Questions and bug reports will most likely not be answered. Feel free to fork it and change it as you need.

## Requirements

| | Tested version |
|---|---|
| Windows | 11 |
| Unity | 2022.3.62f3 (Built-in Render Pipeline) |
| UnityGaussianSplatting | **1.1.2** (1.1.1 also works, **2.0.0 is not supported**) |
| Python | 3.7 (numpy 1.21 / scipy 1.7 / scikit-learn 1.0 / plyfile 0.9 / Pillow 9.5) |

UnityGaussianSplatting 2.0.0 loads PLY files in a different way, so nothing is shown after the import. There is no error and the log still says "Import finished", so check the version.

## Setup

**1. Python**

```
pip install numpy scipy scikit-learn plyfile pillow
```

To import directly from a 4DGaussians model, install these in the Python environment of 4DGaussians and start the GUI from it.

**2. Unity project**

1. In the Package Manager, choose "Add package from git URL" and install UnityGaussianSplatting 1.1.2 ([Git](https://git-scm.com/) must be installed).
   ```
   https://github.com/aras-p/UnityGaussianSplatting.git?path=/package#v1.1.2
   ```
2. In Project Settings > Player > Other Settings, turn off "Auto Graphics API for Windows" and move **Direct3D12** (or Vulkan) to the top. Nothing is shown with Direct3D11. Keep Color Space set to **Linear** (the default for new projects); with Gamma the 3DGS looks dark.
3. Copy `unity/Assets/4DGS` of this repository to `Assets/4DGS` of the project.

**3. Only for 4C4D**

Copy `4c4d_run.example.bat` to `4c4d_run.bat` and change the lines marked `EDIT` for your PC. Choose this file in the Settings tab of the GUI.

## Usage

Close Unity, then start the GUI.

```
python run_pipeline_gui.py
```

1. **Settings tab**: choose the intermediate output folder, the Unity project and the subfolder under `Assets`. To create the scene automatically, check "Start Unity in batchmode and save the scene" and choose `Unity.exe`.
2. **Run tab**: choose the source, check the colliders and post-processing you need, and press Run.

You can switch between Japanese and English at the top right. Your input is saved in `.gui_settings.json` and used the next time.

- Use a different subfolder under `Assets` for each dataset. If PLY files of another dataset are still there, the tool stops so that they do not get mixed.
- If "Build colliders" is off, colliders are not rebuilt. Those already in the intermediate output folder are used.
- The full log of the import in Unity is saved as `unity.log` in the intermediate output folder.

### Sources

| Source | What to set |
|---|---|
| Exported PLY | Folder with `time_00000.ply`, `time_00001.ply`, … |
| 4DGS | 4DGaussians folder, model folder, config |
| 4C4D | `chkpntXXXX.pth` and the dataset used for training (`images/`, `sparse/0`) |

- 4DGS: this calls `export_perframe_3DGS.py` of 4DGaussians, which exports **only the times of the test cameras**. For multipleview datasets that is not every frame. Export the PLY files of all frames yourself and use "Exported PLY".
- 4C4D: "Split into person and background" needs a cylinder around the person in "Extra export arguments". Turn it off if you do not need the split.
  ```
  --cylinder=cx,cy,cz,ux,uy,uz,radius,height --min-height 0.15
  ```
  `c` is the center on the floor and `u` is the up direction, in the coordinates of the training data. Cameras must be in the COLMAP text format (PINHOLE / SIMPLE_PINHOLE) and images must be named `camXX_YYYY.png`.

### Main settings

| Setting | Meaning |
|---|---|
| Parts | Number of body parts (convex hulls) |
| Opacity threshold | Gaussians more transparent than this are not used for colliders |
| Haze filter | Uses only the largest connected cluster (the person). For when the haze around the person gets colliders |
| Max points | Maximum number of points per frame used for splitting into parts |
| Tool color, Range | Color of the part to follow. It does not have to be the whole tool, but it should be long and thin along the axis of the tool. Does not work well if it is close to the skin or the clothes |
| Rod radius | 0 = from the thickness of the colored part |
| Boost the opacity of the person | For a person filmed in front of a black background who looks transparent. Needs person masks `camXX/frame_NNNNN.png` (numbered from 1) |

For 4C4D, start with an opacity threshold of 0.3 and a haze filter of 0.15 (set automatically when you choose 4C4D). The haze filter is in the units of the coordinates, so adjust it to the size of your data.

### Command line

The GUI only calls `run_pipeline.py`, so you can do the same from the command line. The command it runs is shown at the top of the GUI log.

```
python run_pipeline.py --skip-export --ply-dir <PLY folder> --out-dir <output> --unity-project <Unity project> --unity-subdir 4DGS/Clip --unity-exe <Unity.exe>
```

The log uses the language of the OS. To change it, set the environment variable `FDGS_LANG` to `ja` or `en`. The language of the Unity window is chosen in Tools > 4DGS > Window.

## In Unity

The batchmode import creates `Assets/4DGS/Clip/Clip.unity` (the name follows the subfolder). Without batchmode, open Unity and press "Import Folder" in **Tools > 4DGS > Window**.

```
4DGS_Clip                  GaussianSplatSequencer (player), SplatToolTrack (if there is a tool track)
├─ Tool                    moves along the axis of the tool (if there is a tool track)
│  └─ Rod                  can be replaced with your own 3D object
├─ Frames
│  ├─ Frame_00000          3DGS of the frame
│  │  └─ Colliders         one convex hull per part (MeshCollider, convex, Is Trigger)
│  └─ …
└─ Background              static background (if there is a background PLY)
```

- **Orientation and scale**: the coordinates of the training data are kept, so the result may be upside down. Rotate and scale `4DGS_Clip` to fit.
- **Camera and light**: the new scene is empty, so add a camera and so on yourself. This scene is overwritten by the next import. To keep your changes, make your own scene and set it as the "Target scene". Only the 4DGS is replaced there, and its position, rotation and scale are kept.
- **Colliders do not match**: change the flips in Tools > 4DGS > Window and press "Relink".

The body colliders are triggers, so use `OnTriggerEnter` to detect hits. Hits of the tool are reported by the `Hit` event of `SplatToolTrack` (for objects with a non-kinematic `Rigidbody`).

### Replacing the rod with your own 3D object

1. Put your 3D object under `Tool` and delete (or hide) `Rod`.
2. In the editor the tool stays at the first frame, so use it to set the position, rotation and scale of your object. The origin of `Tool` is the center of the colored part, and +Y points to the tip (the side away from the person).

- Hits are checked with the line and radius of the rod, not with the shape of your object. If the tool is longer than the colored part, set `Extend Grip` and `Extend Tip` (in lengths of the colored part) and `Radius Scale` of `SplatToolTrack`.
- The color only gives the axis. The rotation around the axis (such as the direction a racket faces) is not tracked.
- Frames where the tool is missing in the 4DGS are interpolated, and the log shows a warning if 5 or more are missing in a row. Thin tools that move fast often disappear in the trained result.
- To keep your object when you import again, set another scene as the "Target scene".

### Example: receiving hits

```csharp
using FourDGS;
using UnityEngine;

public class HitExample : MonoBehaviour
{
    public SplatToolTrack tool;

    void OnEnable()  { tool.Hit += OnHit; }
    void OnDisable() { tool.Hit -= OnHit; }

    // Called every physics step while the tool touches the object
    void OnHit(Collider other, Vector3 point, Vector3 toolVelocity)
    {
        other.attachedRigidbody.velocity = toolVelocity;
    }
}
```

## Files

| File | Role |
|---|---|
| `run_pipeline_gui.py` | GUI |
| `run_pipeline.py` | Runs all steps |
| `export_4c4d_frames.py` | Exports a 4C4D model as one PLY per frame |
| `build_colliders.py` | Builds the body colliders |
| `build_tool_track.py` | Follows the axis of the colored part of the tool and makes the track (`tool_track.json`) |
| `boost_opacity.py` | Boosts the opacity of the person |
| `colmap_io.py` | Reads COLMAP cameras |
| `fdgs_lang.py` | Display language (Japanese / English) |
| `4c4d_run.example.bat` | Template of the bat file that runs commands in the 4C4D environment |
| `unity/Assets/4DGS/` | Import and playback in Unity |

The comments in the code are in Japanese.

## How this was made

This tool was made using [Claude Code](https://claude.com/claude-code), an AI coding tool by Anthropic.

## License

The programs in this repository are released under the [MIT License](LICENSE). It does not cover the images in `docs/`, the software below, or trained PLY files.

## Software used and licenses

None of these are included in this repository. Check the terms at each source.

- [UnityGaussianSplatting](https://github.com/aras-p/UnityGaussianSplatting) (MIT): rendering in Unity and conversion from PLY to assets
- [4DGaussians](https://github.com/hustvl/4DGaussians) / [4C4D](https://github.com/yangzf-1023/4C4D): training

**Be careful with trained PLY files.** 4DGaussians and 4C4D use parts of the [3D Gaussian Splatting](https://github.com/graphdeco-inria/gaussian-splatting) code by Inria, which is for research and evaluation only. Commercial use needs permission.

## Data in the images

The images were made from models we trained on public datasets. The datasets are not included here.

- Body colliders: "standup" from [D-NeRF](https://github.com/albertpumarola/D-NeRF) (Pumarola et al., CVPR 2021)
- Rod on the axis of a tool: "softball" from the [CMU Panoptic Studio](http://domedb.perception.cs.cmu.edu/) dataset (Joo et al.), prepared by [Dynamic 3D Gaussians](https://github.com/JonathonLuiten/Dynamic3DGaussians) (Luiten et al.). The dataset is for non-commercial research only
