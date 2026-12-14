#if UNITY_EDITOR
using System.IO;
using UnityEditor;
using UnityEngine;
using static FourDGS.FourDGSLang;

namespace FourDGS
{
    /// <summary>取り込みの操作パネル (Tools > 4DGS > Window)。</summary>
    public class FourDGSWindow : EditorWindow
    {
        const string kPrefBase = "FDGS_BaseRel";
        const string kPrefFps = "FDGS_Fps";

        [MenuItem("Tools/4DGS/Window")]
        public static void Open() => GetWindow<FourDGSWindow>("4DGS").minSize = new Vector2(360, 280);

        void OnGUI()
        {
            int lang = IsJapanese ? 0 : 1;
            int newLang = GUILayout.Toolbar(lang, new[] { "日本語", "English" });
            if (newLang != lang) IsJapanese = newLang == 0;
            EditorGUILayout.Space();

            string baseDir = EditorPrefs.GetString(kPrefBase, "Assets/4DGS/Clip");
            EditorGUILayout.LabelField(Tr("対象フォルダ (ply/ のあるフォルダ)", "Folder to import (contains ply/)"), EditorStyles.boldLabel);
            using (new EditorGUILayout.HorizontalScope())
            {
                EditorGUILayout.SelectableLabel(baseDir, EditorStyles.textField, GUILayout.Height(EditorGUIUtility.singleLineHeight));
                if (GUILayout.Button(Tr("選択", "Browse"), GUILayout.Width(60)))
                {
                    PickFolder(baseDir);
                    GUIUtility.ExitGUI();
                }
            }

            float fps = EditorPrefs.GetFloat(kPrefFps, 30f);
            float newFps = EditorGUILayout.FloatField(Tr("再生 FPS", "Playback FPS"), fps);
            if (newFps > 0f && newFps != fps) EditorPrefs.SetFloat(kPrefFps, newFps);

            EditorGUILayout.Space();
            EditorGUILayout.LabelField(Tr("コライダーの軸反転", "Flip the colliders"), EditorStyles.boldLabel);
            FlipToggle(Tr("X を反転", "Flip X"), FourDGSImporter.kPrefFlipX, false);
            FlipToggle(Tr("Y を反転 (既定 ON)", "Flip Y (on by default)"), FourDGSImporter.kPrefFlipY, true);
            FlipToggle(Tr("Z を反転", "Flip Z"), FourDGSImporter.kPrefFlipZ, false);
            EditorGUILayout.HelpBox(Tr("コライダーが 3DGS とずれるときは、反転を変えて Relink を押してください。",
                                       "If the colliders do not match the 3DGS, change the flips and press Relink."), MessageType.Info);

            EditorGUILayout.Space();
            bool valid = Directory.Exists(FourDGSImporter.ToAbs(baseDir));
            using (new EditorGUI.DisabledScope(!valid))
            using (new EditorGUILayout.HorizontalScope())
            {
                if (GUILayout.Button("Import Folder", GUILayout.Height(32)))
                    FourDGSImporter.Import(baseDir, EditorPrefs.GetFloat(kPrefFps, 30f));
                if (GUILayout.Button("Relink", GUILayout.Height(32)))
                    FourDGSImporter.Relink(baseDir, EditorPrefs.GetFloat(kPrefFps, 30f));
            }
            EditorGUILayout.LabelField(valid
                ? Tr("Import Folder: 今のシーンに 4DGS を作る (あれば差し替える)\nRelink: 選択中の 4DGS に、3DGS・コライダー・FPS を割り当て直す",
                     "Import Folder: create the 4DGS in the current scene (replaces an existing one)\nRelink: reassign the 3DGS, colliders and FPS of the selected 4DGS")
                : Tr("対象フォルダがありません。選択してください。", "The folder does not exist. Choose another one."), EditorStyles.wordWrappedMiniLabel);
        }

        static void PickFolder(string current)
        {
            string start = FourDGSImporter.ToAbs(current);
            string abs = EditorUtility.OpenFolderPanel(Tr("ply/ のあるフォルダ", "Folder that contains ply/"), Directory.Exists(start) ? start : Application.dataPath, "");
            if (string.IsNullOrEmpty(abs)) return;
            string rel = FourDGSImporter.AbsToAssetsRel(abs);
            if (rel == null)
            {
                EditorUtility.DisplayDialog("4DGS", Tr("Assets 内のフォルダを選んでください。", "Choose a folder inside Assets."), "OK");
                return;
            }
            EditorPrefs.SetString(kPrefBase, rel);
            EditorPrefs.SetFloat(kPrefFps, FourDGSImporter.ReadFps(rel, EditorPrefs.GetFloat(kPrefFps, 30f)));
        }

        static void FlipToggle(string label, string key, bool defaultValue)
        {
            bool current = EditorPrefs.GetBool(key, defaultValue);
            bool next = EditorGUILayout.ToggleLeft(label, current);
            if (next != current) EditorPrefs.SetBool(key, next);
        }
    }
}
#endif
