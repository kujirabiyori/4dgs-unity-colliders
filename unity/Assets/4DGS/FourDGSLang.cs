using System;
using UnityEngine;

namespace FourDGS
{
    /// <summary>
    /// 表示の言語 (日本語 / 英語)。環境変数 FDGS_LANG (run_pipeline.py から)、
    /// Tools > 4DGS > Window での選択、OS の言語の順に見る。
    /// </summary>
    public static class FourDGSLang
    {
        const string kPref = "FDGS_Lang";

        public static bool IsJapanese
        {
            get
            {
                string lang = Environment.GetEnvironmentVariable("FDGS_LANG");
#if UNITY_EDITOR
                if (!Application.isBatchMode || string.IsNullOrEmpty(lang)) lang = UnityEditor.EditorPrefs.GetString(kPref, lang);
#endif
                return string.IsNullOrEmpty(lang) ? Application.systemLanguage == SystemLanguage.Japanese : lang == "ja";
            }
#if UNITY_EDITOR
            set => UnityEditor.EditorPrefs.SetString(kPref, value ? "ja" : "en");
#endif
        }

        public static string Tr(string ja, string en) => IsJapanese ? ja : en;
    }
}
