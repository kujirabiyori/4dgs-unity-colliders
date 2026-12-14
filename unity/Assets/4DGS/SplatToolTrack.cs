using System;
using System.Collections.Generic;
using UnityEngine;

namespace FourDGS
{
    /// <summary>
    /// 道具の色の部分の軸 (tool_track.json) に沿って、棒を動かす。
    /// 棒は tool の子なので、別の 3D オブジェクトに差し替えられる。tool は原点が色の部分の真ん中、+Y が先端の向き。
    /// 当たりは棒の線と太さで調べるので、差し替えたら extendGrip / extendTip / radiusScale を合わせる。
    /// 当たったら Hit で知らせる。当たった後の動き (打ち返すなど) は受け取る側で決める。
    /// </summary>
    [RequireComponent(typeof(GaussianSplatSequencer))]
    public class SplatToolTrack : MonoBehaviour
    {
        [Tooltip("tool_track.json written by build_tool_track.py\nbuild_tool_track.py が出力した tool_track.json")]
        public TextAsset trackJson;
        [Tooltip("Object moved along the axis. Put your own 3D object under it\n軸に沿って動かすオブジェクト。この下に好きな 3D オブジェクトを置く")]
        public Transform tool;
        [Tooltip("Rod under the tool. Delete or hide it when you use your own object\ntool の下の棒。自分のオブジェクトを使うときは、消すか隠す")]
        public Transform rod;
        [Tooltip("Extends the rod beyond the colored part on the grip side (1 = length of the colored part)\n握り側へ、色の部分より先まで棒を延ばす長さ (1 = 色の部分の長さ)")]
        public float extendGrip = 0f;
        [Tooltip("Extends the rod beyond the colored part on the tip side (1 = length of the colored part)\n先端側へ、色の部分より先まで棒を延ばす長さ (1 = 色の部分の長さ)")]
        public float extendTip = 0f;
        [Tooltip("Scale of the rod radius\n棒の太さの倍率")]
        public float radiusScale = 1f;
        [Tooltip("Layers that can be hit\n当たり判定の対象レイヤー")]
        public LayerMask hitLayers = ~0;
        [Tooltip("Checks per physics step (keeps fast swings from passing through)\n1 物理ステップの間を何分割して調べるか (速い振りのすり抜けを防ぐ)")]
        [Range(1, 32)] public int sweepSteps = 8;
        [Tooltip("A jump of more frames than this in one physics step is treated as a seek: no hits\n1 物理ステップでこれ以上コマが進んだら、頭出しとみなして当たりを調べない")]
        public float maxFrameStep = 8f;

        /// <summary>動く Rigidbody に当たった (相手, 当たった点, その点の道具の速度。ワールド座標)。
        /// 触れている間、物理ステップごとに呼ばれる。</summary>
        public event Action<Collider, Vector3, Vector3> Hit;

        [Serializable] private class FrameData { public float[] grip; public float[] tip; }
        [Serializable] private class TrackData { public float radius; public FrameData[] frames; }

        private Vector3[] mid;
        private Quaternion[] rot;   // +Y が先端の向き
        private float[] length;
        private float radius;
        private GaussianSplatSequencer sequencer;
        private float prevT = -1f;
        private float lateFrame = -1f, lateTime;
        private readonly HashSet<Rigidbody> hitThisStep = new HashSet<Rigidbody>();
        private readonly Collider[] overlap = new Collider[32];

        /// <summary>棒の太さ (半径、ワールド単位)。</summary>
        public float WorldRadius => radius * radiusScale * Mathf.Abs(transform.lossyScale.x);

        void Awake() => Load();

        void OnValidate()
        {
            if (!Application.isPlaying) Load();
            PlaceTool(Application.isPlaying && sequencer != null ? sequencer.PlaybackFrame : 0f);
        }

        /// <summary>trackJson を読み直す。</summary>
        public void Load()
        {
            sequencer = GetComponent<GaussianSplatSequencer>();
            mid = null;
            if (trackJson == null) { if (Application.isPlaying) Debug.LogWarning(FourDGSLang.Tr("[SplatToolTrack] trackJson が未設定です", "[SplatToolTrack] trackJson is not set")); return; }
            var data = JsonUtility.FromJson<TrackData>(trackJson.text);
            if (data == null || data.frames == null || data.frames.Length < 2)
            {
                Debug.LogWarning(FourDGSLang.Tr("[SplatToolTrack] 軌跡を読めません: ", "[SplatToolTrack] Could not read the track: ") + trackJson.name);
                return;
            }
            radius = data.radius;
            int n = data.frames.Length;
            mid = new Vector3[n];
            rot = new Quaternion[n];
            length = new float[n];
            for (int i = 0; i < n; i++)
            {
                var f = data.frames[i];
                Vector3 g = new Vector3(f.grip[0], f.grip[1], f.grip[2]), p = new Vector3(f.tip[0], f.tip[1], f.tip[2]);
                mid[i] = (g + p) * 0.5f;
                length[i] = Vector3.Distance(g, p);
                // 軸だけでは軸まわりの回転は分からないので、前のコマから一番少ない回転でつなぐ
                Quaternion prev = i == 0 ? Quaternion.identity : rot[i - 1];
                rot[i] = Quaternion.FromToRotation(prev * Vector3.up, p - g) * prev;
            }

            var container = sequencer.parentContainer;
            if (Application.isPlaying && container != null && container.transform.childCount != n)
                Debug.LogWarning(FourDGSLang.Tr("[SplatToolTrack] コマ数が違います: 軌跡 ", "[SplatToolTrack] Different frame counts: track ")
                                 + $"{n} / 4DGS {container.transform.childCount}");
        }

        /// <summary>コマ t (小数可) での、色の部分の真ん中・向き (+Y が先端)・長さ (ローカル座標)。</summary>
        private void AxisPose(float t, out Vector3 center, out Quaternion rotation, out float len)
        {
            int i = Mathf.Clamp(Mathf.FloorToInt(t), 0, mid.Length - 2);
            float s = Mathf.Clamp01(t - i);
            center = Vector3.Lerp(mid[i], mid[i + 1], s);
            rotation = Quaternion.Slerp(rot[i], rot[i + 1], s);
            len = Mathf.Lerp(length[i], length[i + 1], s);
        }

        /// <summary>コマ t (小数可) での棒の両端 (ローカル座標)。g = 握り側、p = 先端。</summary>
        public void LocalPose(float t, out Vector3 g, out Vector3 p)
        {
            AxisPose(t, out Vector3 center, out Quaternion rotation, out float len);
            Vector3 axis = rotation * Vector3.up;
            g = center - axis * (len * (0.5f + extendGrip));
            p = center + axis * (len * (0.5f + extendTip));
        }

        /// <summary>コマ t での棒の両端 (ワールド座標)。</summary>
        public void WorldPose(float t, out Vector3 g, out Vector3 p)
        {
            LocalPose(t, out g, out p);
            g = transform.TransformPoint(g);
            p = transform.TransformPoint(p);
        }

        /// <summary>コマ t での、握り側 0 〜 先端 1 の位置 u の速度 (ワールド単位/秒)。</summary>
        public Vector3 WorldVelocity(float t, float u)
        {
            float t0 = Mathf.Max(0f, t - 0.25f), t1 = Mathf.Min(mid.Length - 1, t + 0.25f);
            if (t1 <= t0) return Vector3.zero;
            WorldPose(t0, out Vector3 ga, out Vector3 pa);
            WorldPose(t1, out Vector3 gb, out Vector3 pb);
            return (Vector3.Lerp(gb, pb, u) - Vector3.Lerp(ga, pa, u)) / (t1 - t0) * sequencer.targetFPS;
        }

        void LateUpdate()
        {
            lateFrame = sequencer.PlaybackFrame;
            lateTime = Time.time;
            PlaceTool(lateFrame);
        }

        /// <summary>tool と棒を、コマ t の軸に合わせる。</summary>
        public void PlaceTool(float t)
        {
            if (mid == null || tool == null) return;
            AxisPose(t, out Vector3 center, out Quaternion rotation, out float len);
            tool.localPosition = center;
            tool.localRotation = rotation;
            if (rod == null) return;
            float r = radius * radiusScale;
            rod.localPosition = Vector3.up * (len * (extendTip - extendGrip) * 0.5f);
            rod.localRotation = Quaternion.identity;
            rod.localScale = new Vector3(2f * r, len * (1f + extendGrip + extendTip) * 0.5f + r, 2f * r);   // Capsule の高さは 2
        }

        // シーケンサは描画ごとにしか進まないので、描画が遅いと物理ステップの間は道具が止まってしまう。
        // 最後の描画からの経過時間でコマを補う
        private float PhysicsFrame()
        {
            float t = sequencer.PlaybackFrame;
            if (sequencer.isPlaying && lateFrame >= 0f && Mathf.Abs(t - lateFrame) < 0.01f)
                t += Mathf.Max(0f, Time.time - lateTime) * sequencer.targetFPS;
            return Mathf.Clamp(t, 0f, mid.Length - 1);
        }

        void FixedUpdate()
        {
            if (mid == null) return;
            if (!sequencer.isPlaying) { prevT = -1f; return; }

            float t0 = prevT, t1 = PhysicsFrame();
            prevT = t1;
            // ループで先頭に戻ったとき・大きく飛んだときは、間がつながっていない
            if (t0 < 0f || t1 < t0 || t1 - t0 > maxFrameStep) return;

            WorldPose(t1, out Vector3 gNow, out Vector3 pNow);
            float r = WorldRadius;
            float reach = Vector3.Distance(gNow, pNow) + r + 1f;   // 1 は、1 ステップで動く分の余裕
            int n = Physics.OverlapSphereNonAlloc((gNow + pNow) * 0.5f, reach, overlap, hitLayers, QueryTriggerInteraction.Ignore);
            hitThisStep.Clear();
            for (int j = 0; j < n; j++)
            {
                Rigidbody rb = overlap[j].attachedRigidbody;
                if (rb == null || rb.isKinematic || hitThisStep.Contains(rb)) continue;
                // 相手は球とみなし、道具も相手も動いたものとして、細かく区切って距離を調べる
                float otherR = overlap[j].bounds.extents.x;
                Vector3 end = rb.worldCenterOfMass, start = end - rb.velocity * Time.fixedDeltaTime;
                for (int k = 1; k <= sweepSteps; k++)
                {
                    float a = (float)k / sweepSteps;
                    float t = Mathf.Lerp(t0, t1, a);
                    WorldPose(t, out Vector3 g, out Vector3 p);
                    Vector3 other = Vector3.Lerp(start, end, a), axis = p - g;
                    float u = Mathf.Clamp01(Vector3.Dot(other - g, axis) / Mathf.Max(axis.sqrMagnitude, 1e-8f));
                    Vector3 point = g + axis * u;
                    if (Vector3.Distance(other, point) > r + otherR) continue;
                    hitThisStep.Add(rb);
                    Hit?.Invoke(overlap[j], point, WorldVelocity(t, u));
                    break;
                }
            }
        }

        void OnDrawGizmosSelected()
        {
            if (mid == null && trackJson != null) Load();
            if (mid == null) return;
            WorldPose(Application.isPlaying ? sequencer.PlaybackFrame : 0f, out Vector3 g, out Vector3 p);
            Gizmos.color = Color.cyan;
            Gizmos.DrawLine(g, p);
            Gizmos.DrawWireSphere(g, WorldRadius);
            Gizmos.DrawWireSphere(p, WorldRadius);
        }
    }
}
