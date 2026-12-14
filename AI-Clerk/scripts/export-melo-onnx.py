"""Optional local export: preserve Korean BERT features and official infer parameters."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
from melo_worker import KoreanMelo


def main():
    import torch
    import onnx
    directory = ROOT / '.models/melo-korean'
    output = directory / 'model.onnx'
    if output.exists():
        raise ValueError('Existing ONNX preserved; export to a new filename for another revision')
    engine = KoreanMelo(dict(model_path=str(directory), speed=1.05, speaker='KR'), 4)

    class Wrapper(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = engine.model

        def forward(self, phones, lengths, tones, languages, features, length_scale):
            return self.model.infer(phones, lengths, torch.tensor([0]), tones, languages,
                torch.zeros(1, 1024, phones.shape[1]), features,
                sdp_ratio=.2, noise_scale=.6, noise_scale_w=.8, length_scale=length_scale)[0]

    n = 40
    args = (torch.ones(1, n, dtype=torch.int64), torch.tensor([n]),
            torch.zeros(1, n, dtype=torch.int64), torch.zeros(1, n, dtype=torch.int64),
            torch.zeros(1, 768, n), torch.tensor([1 / 1.05]))
    partial = directory / 'model.exporting.onnx'
    try:
        torch.onnx.export(Wrapper().eval(), args, str(partial), dynamo=False, opset_version=17,
            input_names=['phones', 'lengths', 'tones', 'languages', 'features', 'length_scale'],
            output_names=['audio'], dynamic_axes={
                'phones': {1: 'tokens'}, 'tones': {1: 'tokens'}, 'languages': {1: 'tokens'},
                'features': {2: 'tokens'}, 'audio': {2: 'samples'}})
        onnx.checker.check_model(str(partial))
        partial.rename(output)
    finally:
        partial.unlink(missing_ok=True)
    import hashlib
    metadata = {'source_revision': '209145371cff8fc3bd60d7be902ea69cbdb7965a',
                'model_revision': '0207e5adfc90129a51b6b03d89be6d84360ed323',
                'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                'opset': 17, 'bert': 'preserved; no zero-feature shortcut', 'precision': 'float32'}
    output.with_suffix('.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print('Exported', output)


if __name__ == '__main__':
    main()
