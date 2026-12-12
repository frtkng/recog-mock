#!/usr/bin/env bash
# MVP2.1 phase-1 experiments on the GPU host, in order (docs/mvp2.1/experiment_plan.md).
# Runs ON the host as the app user, best started detached so an SSM disconnect does not stop it:
#
#   nohup cosmos_mvp/ops/ec2/run_mvp21.sh > ~/recog-mvp2/outputs/exp/phase1.log 2>&1 &
#
# Every experiment run is resumable (trial ids); re-running this script skips finished
# trials. NIM setting changes recreate the NIM container (model from the cache).
# Stops (exit 3) when the NIM is not ready within 20 min.
set -uo pipefail
cd "$(dirname "$0")/../../.."
S=cosmos_mvp/ops/ec2/stack.sh
STEPS="${MVP21_STEPS:-a4default a123 bcd e a4kvoff a4specoff default v}"

ts() { date -u +%FT%TZ; }
run() { echo "== $(ts) run $*"; "$S" run python -m cosmos_mvp.exp run "$@"; echo "== $(ts) rc=$?"; }
nim() {
  echo "== $(ts) NIM config: $*"
  if [ "$1" = default ]; then "$S" nim-env --reset; else "$S" nim-env "$@"; fi
  "$S" restart-nim
  "$S" wait-nim 1200 || { echo "== $(ts) NIM not ready; stopping"; exit 3; }
  echo "== $(ts) NIM ready"
}

for step in $STEPS; do
  case "$step" in
    a4default) run A4_restart --label default ;;          # first requests since the instance boot
    a123)      for e in A1_temperature A2_order A3_seed; do run "$e" --label default; done ;;
    a4kvoff)   nim NIM_ENABLE_KV_CACHE_REUSE=false; run A4_restart --label kvoff ;;
    a4specoff) nim NIM_SPECULATIVE_METHOD=none; run A4_restart --label specoff ;;
    default)   nim default ;;
    bcd)       for e in C_server_resize B_vqa_formats B_grounding C_resolution C_roi D_thinking; do run "$e" --label default; done ;;
    e)         for e in E1_blur E1b_blur_g1 E2_fade E3_occlusion E5_color E6_controls; do run "$e" --label default; done ;;
    v)         run V_coco --label default ;;
    *) echo "unknown step $step" >&2; exit 2 ;;
  esac
done
echo "== $(ts) all steps done"
