using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEngine;

namespace FourDGS
{
    /// <summary>
    /// コマ (parentContainer の子) を順に表示して 4DGS として再生する。
    /// コライダーは各コマの子なので、コマと一緒に有効・無効が切り替わる。
    /// </summary>
    public class GaussianSplatSequencer : MonoBehaviour
    {
        [Tooltip("Object whose children are the frames\nコマを子に持つオブジェクト")]
        public GameObject parentContainer;
        [Tooltip("Frames per second (can be changed during playback)\n1 秒あたりのコマ数 (再生中に変えてもよい)")]
        public float targetFPS = 30f;
        public bool isLooping = true;
        public bool playOnAwake = true;

        [Header("State / 状態")]
        public List<GameObject> splatFrames = new List<GameObject>();
        public int currentFrameIndex = 0;
        public bool isPlaying = false;

        /// <summary>コマが切り替わった直後に呼ばれる (引数: コマ番号)。</summary>
        public event Action<int> FrameChanged;

        private float timer;

        private float TimePerFrame => 1f / Mathf.Max(0.1f, targetFPS);

        /// <summary>再生位置 (コマ番号 + 次のコマまでの割合)。</summary>
        public float PlaybackFrame => currentFrameIndex + Mathf.Clamp01(timer / TimePerFrame);

        void Start()
        {
            InitializeFrames();
            if (splatFrames.Count > 0 && playOnAwake) Play();
        }

        private void InitializeFrames()
        {
            splatFrames.Clear();
            if (parentContainer == null)
            {
                Debug.LogWarning(FourDGSLang.Tr("[Sequencer] parentContainer が未設定です", "[Sequencer] parentContainer is not set"));
                return;
            }
            foreach (Transform child in parentContainer.transform)
            {
                splatFrames.Add(child.gameObject);
                child.gameObject.SetActive(false);
            }
            splatFrames.Sort((a, b) => FrameNumber(a.name).CompareTo(FrameNumber(b.name)));
        }

        private static int FrameNumber(string name)
        {
            var m = Regex.Match(name, @"\d+");
            return m.Success ? int.Parse(m.Value) : 0;
        }

        void Update()
        {
            if (!isPlaying || splatFrames.Count == 0) return;
            timer += Time.deltaTime;
            while (isPlaying && timer >= TimePerFrame)   // 描画が遅れたら、その分のコマを進める
            {
                timer -= TimePerFrame;
                AdvanceFrame();
            }
        }

        /// <summary>今のコマから再生する。最後まで再生し終わっていれば最初から。</summary>
        public void Play()
        {
            bool finished = !isLooping && currentFrameIndex >= splatFrames.Count - 1;
            Seek(finished ? 0 : currentFrameIndex);
            isPlaying = true;
        }

        /// <summary>今のコマを表示したまま止める。</summary>
        public void Pause() => isPlaying = false;

        /// <summary>Pause から再開する。</summary>
        public void Resume() => isPlaying = true;

        /// <summary>止めて、すべてのコマを隠す。</summary>
        public void Stop()
        {
            isPlaying = false;
            foreach (var frame in splatFrames) frame.SetActive(false);
            currentFrameIndex = 0;
            timer = 0f;
        }

        /// <summary>指定したコマを表示する (再生中かどうかは変えない)。</summary>
        public void Seek(int index)
        {
            if (splatFrames.Count == 0) return;
            timer = 0f;
            ShowFrame(Mathf.Clamp(index, 0, splatFrames.Count - 1));
        }

        private void AdvanceFrame()
        {
            int next = currentFrameIndex + 1;
            if (next < splatFrames.Count) ShowFrame(next);
            else if (isLooping) ShowFrame(0);
            else isPlaying = false;
        }

        private void ShowFrame(int index)
        {
            if (currentFrameIndex != index && currentFrameIndex < splatFrames.Count)
                splatFrames[currentFrameIndex].SetActive(false);
            currentFrameIndex = index;
            splatFrames[index].SetActive(true);
            FrameChanged?.Invoke(index);
        }
    }
}
