"""MVP2.1: experiments on Cosmos 3 Nano Reasoner as an evaluator (docs/mvp2.1/).

  transforms  deterministic image variants (resize, ROI crop, blur, fading, occlusion, colour ...)
              with the affine map from variant pixels back to the original image
  normalize   answer normalisation (choice / yes-no / colour / number / count / JSON fields)
  spec        experiment, prompt and dataset files (YAML) -> trials with stable ids
  runner      resumable execution against the NIM (append-only JSONL, full provenance)
  analyze     repeatability, sensitivity and accuracy (confirmed ground truth only)

Everything except the runner's HTTP calls runs without a GPU (tests use the fake NIM).
"""
