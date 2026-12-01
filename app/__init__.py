"""recog-mock: RT-DETRv2-L based person-detection agreement evaluator.

Layering (see README):
  pure  : config, metrics, evaluator, alignment   -- no torch / no gradio
  io    : media                                   -- OpenCV / FFmpeg
  model : detector                                -- PyTorch / Transformers
  glue  : pipeline, plots, report                 -- orchestration & output
  ui    : ui                                      -- Gradio only
"""

import os

# Gradio reads this at import time. Set it before anything imports gradio so
# no telemetry call is ever made (requirement: nothing leaves the host).
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

__version__ = "0.1.0"
