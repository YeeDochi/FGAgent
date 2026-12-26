"""What Python's onnxruntime makes of the battles in obs_parity_cases.json, for OnnxBattlePolicyTest.

Run this again after a change of the model or of the battles, with the Python environment of FGAgent:
    python export_policy_parity.py ../../../../../app/src/main/assets/ai/fgo_sim_ppo_v9_best.onnx
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

model = Path(sys.argv[1])
here = Path(__file__).parent
cases = json.loads((here / "obs_parity_cases.json").read_text(encoding="utf-8"))["cases"]
session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])

lines = []
for case in cases:
    mask = np.array([case["mask"]], dtype=np.float32)
    logits = session.run(["masked_logits"], {"obs": np.array([case["obs"]], dtype=np.float32), "action_mask": mask})[0][0]
    action = int(np.argmax(logits))
    legal = logits[mask[0] > 0].astype(np.float64)
    confidence = 1 / np.exp(legal - logits[action]).sum()
    lines.append(json.dumps({"name": case["name"], "action": action, "confidence": round(float(confidence), 6)}))

(here / "policy_parity_cases.json").write_bytes((
    f'{{\n"model_sha256":"{hashlib.sha256(model.read_bytes()).hexdigest()}",\n"cases":[\n' + ",\n".join(lines) + "\n]\n}\n"
).encode())
print(f"{len(lines)} battles, {len({json.loads(x)['action'] for x in lines})} different actions, onnxruntime {ort.__version__}")
