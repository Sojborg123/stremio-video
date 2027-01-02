"""Exercise the bundled inference runtime and its model files on Apple silicon."""
from pathlib import Path
import sys
import onnxruntime as ort

resources = Path(sys.argv[1])
for name in ['yunet', 'glintr100', 'model']:
    session = ort.InferenceSession(str(resources / (name + '.onnx')), providers=['CPUExecutionProvider'])
    assert session.get_inputs() and session.get_outputs()
    print(name, 'loaded')
