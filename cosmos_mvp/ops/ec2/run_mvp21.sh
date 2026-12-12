#!/usr/bin/env bash
# MVP2.1 experiments on the GPU host, in the order given (docs/mvp2.1/experiment_plan.md).
# Runs ON the host as the app user, best started detached so an SSM disconnect does not stop it:
#
#   setsid nohup cosmos_mvp/ops/ec2/run_mvp21.sh [STEP ...] >> ~/recog-mvp2/outputs/exp/phase1.log 2>&1 < /dev/null &
#
# STEP:  <EXPERIMENT>            run with label "default"
#        <EXPERIMENT>@<label>     run with that label (e.g. A4_restart@kvoff)
#        nim:default              clear NIM overrides and recreate the NIM (cold start)
#        nim:KEY=VALUE[,K=V]      NIM overrides (stack.sh nim-env) and recreate the NIM
# Every run is resumable (trial ids): re-running skips finished trials. Exit 3 when the NIM
# is not ready within 20 min after a recreate.
#
# Session 1 (2026-12-12) ran: A4_restart A1_temperature E1_blur B_vqa_formats E1b_blur_g1 E3_occlusion
# E2_fade E5_color E6_controls C_resolution B_grounding ... until the 22:00 auto-stop.
set -uo pipefail
cd "$(dirname "$0")/../../.."
S=cosmos_mvp/ops/ec2/stack.sh
DEFAULT_STEPS="B_grounding C_roi C_server_resize D_thinking A2_order A3_seed A5_reppen
  nim:NIM_ENABLE_KV_CACHE_REUSE=false A4_restart@kvoff nim:NIM_SPECULATIVE_METHOD=none A4_restart@specoff
  nim:default V_coco"
# shellcheck disable=SC2086
[ $# -gt 0 ] || set -- $DEFAULT_STEPS

ts() { date -u +%FT%TZ; }
for step in "$@"; do
  case "$step" in
    nim:default)
      echo "== $(ts) NIM config: default"; "$S" nim-env --reset ;;
    nim:*)
      echo "== $(ts) NIM config: ${step#nim:}"; IFS=, read -r -a kvs <<< "${step#nim:}"; "$S" nim-env "${kvs[@]}" ;;
  esac
  case "$step" in
    nim:*)
      "$S" restart-nim
      "$S" wait-nim 1200 || { echo "== $(ts) NIM not ready; stopping"; exit 3; }
      echo "== $(ts) NIM ready" ;;
    *@*)
      echo "== $(ts) run ${step%@*} --label ${step#*@}"
      "$S" run python -m cosmos_mvp.exp run "${step%@*}" --label "${step#*@}"; echo "== $(ts) rc=$?" ;;
    *)
      echo "== $(ts) run $step --label default"
      "$S" run python -m cosmos_mvp.exp run "$step" --label default; echo "== $(ts) rc=$?" ;;
  esac
done
echo "== $(ts) all steps done"
