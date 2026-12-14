#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using static FourDGS.FourDGSLang;

namespace FourDGS
{
    /// <summary>
    /// run_pipeline.py が Assets/&lt;subdir&gt; に置いた ply/・meshes/・static/・tool_track.json から、
    /// 4DGS の GameObject (コマごとの 3DGS + コライダー + 再生) を作る。
    ///
    /// 保存先:
    ///   batchmode でシーン指定あり : そのシーンの 4DGS だけ差し替えて保存
    ///   batchmode でシーン指定なし : 専用シーン &lt;clip&gt;.unity を作り直して保存
    ///   エディタから               : 今のシーンに置くだけ (保存はしない)
    /// </summary>
    public static class FourDGSImporter
    {
        // UnityGaussianSplatting の内部の名前 (1.1.1 / 1.1.2 で確認)
        const string kAssetCreatorType = "GaussianSplatting.Editor.GaussianSplatAssetCreator";
        const string kRendererType = "GaussianSplatting.Runtime.GaussianSplatRenderer";
        const string kAssetType = "GaussianSplatAsset";
        const string kRendererAssetField = "m_Asset", kRendererOrderField = "m_RenderOrder";
        const string kQualityEnum = "DataQuality", kQualityValue = "Medium";
        const string kInputField = "m_InputFile", kOutputField = "m_OutputFolder",
                     kQualityField = "m_Quality", kCamerasField = "m_ImportCameras";
        const string kCreateMethod = "CreateAsset";

        const BindingFlags kInstance = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic;

        // コライダーの軸反転 (EditorPrefs のキー)
        public const string kPrefFlipX = "FDGS_FlipX";
        public const string kPrefFlipY = "FDGS_FlipY";
        public const string kPrefFlipZ = "FDGS_FlipZ";

        // ------------------------------------------------------------ 入口
        /// <summary>batchmode 用。設定は run_pipeline.py が環境変数で渡す。</summary>
        public static void ImportFromCommandLine()
        {
            string subdir = Environment.GetEnvironmentVariable("FDGS_IMPORT_SUBDIR") ?? "4DGS/Clip";
            if (!TryParseFps(Environment.GetEnvironmentVariable("FDGS_IMPORT_FPS"), out float fps)) fps = 30f;
            Import("Assets/" + subdir.Replace('\\', '/').Trim('/'), fps, Environment.GetEnvironmentVariable("FDGS_IMPORT_SCENE"));
        }

        /// <summary>baseDir の中身から 4DGS を作る。同じ名前の 4DGS があれば、位置・回転・拡大を引き継いで差し替える。</summary>
        public static void Import(string baseDir, float fps, string scenePath = null)
        {
            string plyAbs = ToAbs(baseDir + "/ply");
            var plyFiles = Directory.Exists(plyAbs)
                ? Directory.GetFiles(plyAbs, "*.ply").OrderBy(p => p, StringComparer.Ordinal).ToArray() : new string[0];
            if (plyFiles.Length == 0) { Debug.LogError(Tr($"[4DGS] PLY がありません: {baseDir}/ply", $"[4DGS] No PLY files: {baseDir}/ply")); return; }

            // 変換した直後はまだ読み込めないので、全部変換して Refresh してから割り当てる
            CreateSplatAssets(plyFiles, baseDir + "/gsassets");

            string clipName = baseDir.Substring(baseDir.LastIndexOf('/') + 1);
            Scene scene = OpenTargetScene(baseDir, clipName, scenePath, out string savePath);

            var root = new GameObject("4DGS_" + clipName);
            SceneManager.MoveGameObjectToScene(root, scene);
            TakeOverPlacement(scene, root);
            if (!root.TryGetComponent(out GaussianSplatSequencer sequencer)) sequencer = root.AddComponent<GaussianSplatSequencer>();
            var frames = new GameObject("Frames");
            frames.transform.SetParent(root.transform, false);
            sequencer.parentContainer = frames;
            for (int i = 0; i < plyFiles.Length; i++)
                new GameObject($"Frame_{i:D5}").transform.SetParent(frames.transform, false);

            LinkAll(root, baseDir, fps);
            AddStaticBackground(root, baseDir);

            if (savePath == null) EditorSceneManager.MarkSceneDirty(scene);
            else if (EditorSceneManager.SaveScene(scene, savePath)) Debug.Log(Tr($"[4DGS] シーンを保存: {savePath}", $"[4DGS] Scene saved: {savePath}"));
            else Debug.LogError(Tr($"[4DGS] シーンを保存できません: {savePath}", $"[4DGS] Could not save the scene: {savePath}"));
            Debug.Log(Tr($"[4DGS] 取り込み完了: {root.name} ({plyFiles.Length} コマ)", $"[4DGS] Import finished: {root.name} ({plyFiles.Length} frames)"));
        }

        /// <summary>今ある 4DGS に、3DGS・コライダー・FPS を割り当て直す。</summary>
        public static void Relink(string baseDir, float fps)
        {
            var root = FindRoot(baseDir);
            if (root == null)
            {
                Debug.LogError(Tr("[4DGS] 4DGS が見つかりません。Hierarchy で選ぶか、先に Import してください。",
                                  "[4DGS] No 4DGS found. Select it in the Hierarchy, or import it first."));
                return;
            }
            LinkAll(root, baseDir, fps);
            EditorSceneManager.MarkSceneDirty(root.scene);
            Debug.Log(Tr($"[4DGS] 割り当て直しました: {root.name}", $"[4DGS] Relinked: {root.name}"));
        }

        // ------------------------------------------------------------ シーン
        static Scene OpenTargetScene(string baseDir, string clipName, string scenePath, out string savePath)
        {
            savePath = null;
            if (!string.IsNullOrEmpty(scenePath))
            {
                scenePath = scenePath.Replace('\\', '/');
                savePath = scenePath.StartsWith("Assets/") ? scenePath : AbsToAssetsRel(scenePath);
                if (savePath == null) Debug.LogError(Tr(
                    $"[4DGS] 作業シーンが Assets の外にあるので、専用シーンに保存します: {scenePath}",
                    $"[4DGS] The target scene is outside Assets, so a new scene is used instead: {scenePath}"));
                else if (File.Exists(ToAbs(savePath))) return EditorSceneManager.OpenScene(savePath, OpenSceneMode.Single);
            }
            if (!Application.isBatchMode) return SceneManager.GetActiveScene();
            savePath = savePath ?? $"{baseDir}/{clipName}.unity";
            return EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        }

        /// <summary>同じ名前の古い 4DGS を消し、その位置・回転・拡大と、道具 (差し替えた 3D オブジェクトと設定) を root に移す。</summary>
        static void TakeOverPlacement(Scene scene, GameObject root)
        {
            foreach (var old in scene.GetRootGameObjects())
            {
                if (old == root || old.name != root.name) continue;
                root.transform.localPosition = old.transform.localPosition;
                root.transform.localRotation = old.transform.localRotation;
                root.transform.localScale = old.transform.localScale;
                if (old.TryGetComponent(out SplatToolTrack oldTrack))
                {
                    var track = root.AddComponent<SplatToolTrack>();
                    EditorUtility.CopySerialized(oldTrack, track);
                    if (track.tool != null) track.tool.SetParent(root.transform, false);
                }
                UnityEngine.Object.DestroyImmediate(old);
            }
        }

        static GameObject FindRoot(string baseDir)
        {
            var selected = Selection.activeGameObject;
            if (selected != null && CollectFrames(selected).Count > 0) return selected;
            return GameObject.Find("4DGS_" + baseDir.Substring(baseDir.LastIndexOf('/') + 1));
        }

        static List<GameObject> CollectFrames(GameObject root) =>
            root.GetComponentsInChildren<Transform>(true)
                .Where(t => Regex.IsMatch(t.name, @"^Frame_\d+$"))
                .OrderBy(t => TrailingNumber(t.name))
                .Select(t => t.gameObject).ToList();

        static int TrailingNumber(string name)
        {
            var m = Regex.Match(name, @"\d+$");
            return m.Success ? int.Parse(m.Value) : 0;
        }

        // ------------------------------------------------------------ 割り当て
        static void LinkAll(GameObject root, string baseDir, float fps)
        {
            var frames = CollectFrames(root);
            var assets = LoadSplatAssets(baseDir + "/gsassets", baseDir + "/ply");
            if (assets.Count != frames.Count)
                Debug.LogWarning(Tr($"[4DGS] コマ {frames.Count} 個に対して、変換した 3DGS が {assets.Count} 個です",
                                    $"[4DGS] {frames.Count} frames, but {assets.Count} converted 3DGS assets"));

            var sequencer = root.GetComponent<GaussianSplatSequencer>();
            if (sequencer != null) sequencer.targetFPS = fps;

            var toolJson = AssetDatabase.LoadAssetAtPath<TextAsset>(baseDir + "/tool_track.json");
            if (toolJson != null)
            {
                if (!root.TryGetComponent(out SplatToolTrack track)) track = root.AddComponent<SplatToolTrack>();
                track.trackJson = toolJson;
                if (track.tool == null) AddRod(track);
                track.Load();
                track.PlaceTool(0f);
                EditorUtility.SetDirty(track);
            }

            int assigned = 0, withColliders = 0;
            for (int i = 0; i < frames.Count; i++)
            {
                if (i < assets.Count && AssignSplat(frames[i], assets[i])) assigned++;
                var old = frames[i].transform.Find("Colliders");
                if (old != null) UnityEngine.Object.DestroyImmediate(old.gameObject);
                if (AttachColliders($"{baseDir}/meshes/frame_{i:D5}.obj", frames[i].transform)) withColliders++;
                frames[i].SetActive(i == 0);   // 編集中は先頭のコマだけ見せる
            }
            AssetDatabase.SaveAssets();
            Debug.Log(Tr($"[4DGS] 3DGS: {assigned}/{frames.Count} コマ、コライダー: {withColliders}/{frames.Count} コマ",
                         $"[4DGS] 3DGS: {assigned}/{frames.Count} frames, colliders: {withColliders}/{frames.Count} frames"));
        }

        /// <summary>軸に沿って動く Tool と、その下の棒を作る。</summary>
        static void AddRod(SplatToolTrack track)
        {
            track.tool = new GameObject("Tool").transform;
            track.tool.SetParent(track.transform, false);
            var rod = GameObject.CreatePrimitive(PrimitiveType.Capsule);
            rod.name = "Rod";
            UnityEngine.Object.DestroyImmediate(rod.GetComponent<Collider>());   // 当たりは SplatToolTrack が調べる
            rod.transform.SetParent(track.tool, false);
            track.rod = rod.transform;
        }

        static bool AssignSplat(GameObject go, UnityEngine.Object asset)
        {
            Type type = FindType(kRendererType);
            FieldInfo field = type?.GetField(kRendererAssetField, kInstance);
            if (field == null) return false;
            var renderer = go.GetComponent(type);
            if (renderer == null) renderer = go.AddComponent(type);
            field.SetValue(renderer, asset);
            EditorUtility.SetDirty(renderer);
            return true;
        }

        /// <summary>static/*.ply (動かない背景) があれば、常に表示する Background を作る。</summary>
        static void AddStaticBackground(GameObject root, string baseDir)
        {
            string abs = ToAbs(baseDir + "/static");
            var plys = Directory.Exists(abs) ? Directory.GetFiles(abs, "*.ply") : new string[0];
            if (plys.Length == 0) return;
            CreateSplatAssets(plys, baseDir + "/gsassets_static");
            foreach (var asset in LoadSplatAssets(baseDir + "/gsassets_static", baseDir + "/static"))
            {
                var background = new GameObject("Background");
                background.transform.SetParent(root.transform, false);
                // 人と同じ位置にあるので、順番を決めないと人の手前に描かれることがある
                if (AssignSplat(background, asset)) SetField(background.GetComponent(FindType(kRendererType)), kRendererOrderField, -1);
            }
        }

        // ------------------------------------------------------------ PLY -> GaussianSplatAsset
        static void CreateSplatAssets(string[] plyFiles, string outDir)
        {
            Type type = FindType(kAssetCreatorType);
            MethodInfo create = type?.GetMethod(kCreateMethod, kInstance);
            if (create == null)
            {
                Debug.LogError(Tr("[4DGS] 変換の機能が見つかりません。UnityGaussianSplatting 1.1.2 を入れてください。",
                                  "[4DGS] The 3DGS asset creator was not found. Install UnityGaussianSplatting 1.1.2."));
                return;
            }
            Directory.CreateDirectory(ToAbs(outDir));
            AssetDatabase.Refresh();
            try
            {
                for (int i = 0; i < plyFiles.Length; i++)
                {
                    EditorUtility.DisplayProgressBar("4DGS", Tr("3DGS を変換", "Converting 3DGS") + $" {i + 1}/{plyFiles.Length}", (float)i / plyFiles.Length);
                    string asset = ToAbs($"{outDir}/{Path.GetFileNameWithoutExtension(plyFiles[i])}.asset");
                    if (File.Exists(asset) && File.GetLastWriteTimeUtc(asset) >= File.GetLastWriteTimeUtc(plyFiles[i])) continue;

                    var creator = ScriptableObject.CreateInstance(type);
                    SetField(creator, kInputField, plyFiles[i]);
                    SetField(creator, kOutputField, outDir);
                    SetField(creator, kCamerasField, false);
                    SetField(creator, kQualityField, Enum.Parse(type.GetNestedType(kQualityEnum, BindingFlags.Public | BindingFlags.NonPublic), kQualityValue));
                    try { create.Invoke(creator, null); }
                    catch (TargetInvocationException e) { Debug.LogError(Tr("[4DGS] 変換できません", "[4DGS] Could not convert") + $": {plyFiles[i]}: {e.InnerException?.Message}"); }
                    UnityEngine.Object.DestroyImmediate(creator);
                }
            }
            finally { EditorUtility.ClearProgressBar(); }
            AssetDatabase.SaveAssets();
            AssetDatabase.Refresh();
        }

        /// <summary>変換済みの 3DGS を名前順に返す。元の PLY がもう無いもの (前のデータの残り) は除く。</summary>
        static List<UnityEngine.Object> LoadSplatAssets(string assetDir, string plyDir)
        {
            if (!AssetDatabase.IsValidFolder(assetDir)) return new List<UnityEngine.Object>();
            return AssetDatabase.FindAssets("t:" + kAssetType, new[] { assetDir })
                .Select(AssetDatabase.GUIDToAssetPath)
                .Where(p => File.Exists(ToAbs($"{plyDir}/{Path.GetFileNameWithoutExtension(p)}.ply")))
                .OrderBy(p => p, StringComparer.Ordinal)
                .Select(AssetDatabase.LoadAssetAtPath<UnityEngine.Object>)
                .Where(o => o != null).ToList();
        }

        // ------------------------------------------------------------ コライダー
        /// <summary>OBJ の部位ごとに、convex・Is Trigger の MeshCollider を付ける。</summary>
        static bool AttachColliders(string objPath, Transform frame)
        {
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(objPath);
            if (model == null) return false;
            var flip = new Vector3(
                EditorPrefs.GetBool(kPrefFlipX, false) ? -1f : 1f,
                EditorPrefs.GetBool(kPrefFlipY, true) ? -1f : 1f,
                EditorPrefs.GetBool(kPrefFlipZ, false) ? -1f : 1f);

            // 部位は、1 つのメッシュのサブメッシュか、別々のメッシュとして読み込まれる
            var parts = new List<Mesh>();
            foreach (var mf in model.GetComponentsInChildren<MeshFilter>(true))
                for (int s = 0; s < mf.sharedMesh.subMeshCount; s++)
                {
                    int id = mf.sharedMesh.subMeshCount > 1 ? s : TrailingNumber(mf.name);
                    parts.Add(ExtractSubmesh(mf.sharedMesh, s, flip, $"Part_{id:D2}"));
                }
            if (parts.Count == 0) return false;

            // シーンを保存しても参照が残るように、メッシュをアセットにする
            string meshAsset = objPath.Substring(0, objPath.Length - ".obj".Length) + "_col.asset";
            AssetDatabase.DeleteAsset(meshAsset);
            AssetDatabase.CreateAsset(parts[0], meshAsset);
            foreach (var mesh in parts.Skip(1)) AssetDatabase.AddObjectToAsset(mesh, meshAsset);

            var container = new GameObject("Colliders");
            container.transform.SetParent(frame, false);
            foreach (var mesh in parts)
            {
                var go = new GameObject(mesh.name);
                go.transform.SetParent(container.transform, false);
                var col = go.AddComponent<MeshCollider>();
                col.convex = true;
                col.isTrigger = true;
                col.sharedMesh = mesh;
            }
            return true;
        }

        static Mesh ExtractSubmesh(Mesh src, int submesh, Vector3 flip, string name)
        {
            int[] tris = src.GetTriangles(submesh);
            Vector3[] srcVerts = src.vertices;
            var remap = new Dictionary<int, int>();
            var verts = new List<Vector3>();
            for (int i = 0; i < tris.Length; i++)
            {
                if (!remap.TryGetValue(tris[i], out int index))
                {
                    index = remap[tris[i]] = verts.Count;
                    verts.Add(Vector3.Scale(srcVerts[tris[i]], flip));
                }
                tris[i] = index;
            }
            if (flip.x * flip.y * flip.z < 0f) Array.Reverse(tris);   // 奇数回の反転で裏返った面を戻す
            var mesh = new Mesh { name = name };
            mesh.SetVertices(verts);
            mesh.SetTriangles(tris, 0);
            return mesh;
        }

        // ------------------------------------------------------------ 補助
        static void SetField(object obj, string name, object value)
        {
            var field = obj.GetType().GetField(name, kInstance);
            if (field == null) Debug.LogWarning(Tr($"[4DGS] {obj.GetType().Name}.{name} が見つかりません", $"[4DGS] {obj.GetType().Name}.{name} not found"));
            else field.SetValue(obj, value);
        }

        static Type FindType(string fullName) =>
            AppDomain.CurrentDomain.GetAssemblies().Select(a => a.GetType(fullName)).FirstOrDefault(t => t != null);

        static bool TryParseFps(string text, out float fps) =>
            float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out fps) && fps > 0f;

        /// <summary>コライダー作成時に記録した FPS。なければ fallback。</summary>
        internal static float ReadFps(string baseDir, float fallback)
        {
            var meta = AssetDatabase.LoadAssetAtPath<TextAsset>(baseDir + "/collider_meta.json");
            var m = Regex.Match(meta != null ? meta.text : "", "\"fps\"\\s*:\\s*([0-9.]+)");
            return m.Success && TryParseFps(m.Groups[1].Value, out float fps) ? fps : fallback;
        }

        /// <summary>絶対パスを "Assets/..." に直す。Assets の外なら null。</summary>
        internal static string AbsToAssetsRel(string abs)
        {
            string data = Application.dataPath + "/";
            abs = (abs ?? "").Replace('\\', '/');
            return abs.StartsWith(data, StringComparison.OrdinalIgnoreCase) ? "Assets/" + abs.Substring(data.Length) : null;
        }

        internal static string ToAbs(string assetRel) => Application.dataPath + assetRel.Substring("Assets".Length);
    }
}
#endif
