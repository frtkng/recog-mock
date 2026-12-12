"""recog-mock MVP2: Cosmos 3 Nano Reasoner (NIM) semantic-level evaluator.

Layering (docs/mvp2/design.md):
  pure  : config, grounding, vqa, compare   -- stdlib only (compare reuses app.metrics)
  io    : client (NIM HTTP, stdlib urllib), images (Pillow), store (files)
  glue  : evaluate (one image / an image pair, UI-independent), cli
  ui    : ui, main                         -- Gradio only
  dev   : fake_nim                         -- stdlib HTTP server, clearly marked FAKE

MVP2 is independent of the MVP1 RT-DETR pipeline: it needs neither torch nor a GPU.
"""

import os

# Gradio reads this at import time; nothing may leave the host.
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

__version__ = "0.1.0"
