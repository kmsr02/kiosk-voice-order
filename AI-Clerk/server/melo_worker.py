"""CPU Korean inference using pinned Melo layers and its unchanged G2P rules.

Uses the same BERT layer, blank insertion and infer defaults as upstream api.py.
Only KR modules load; no unrelated Japanese/Chinese models or runtime downloads.
"""
import base64
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


class KoreanMelo:
    def __init__(self, value, threads):
        import numpy as np
        import torch
        from transformers import AutoModelForMaskedLM, AutoTokenizer
        directory = Path(value['model_path'])
        if not (directory / 'nltk_data/corpora/cmudict.zip').is_file():
            raise ValueError('Melo pronunciation dictionary missing; rerun setup-melo-tts.py')
        os.environ['MELO_BERT_PATH'] = str(directory / 'bert')
        os.environ['NLTK_DATA'] = str(directory / 'nltk_data')
        sys.path.insert(0, str(ROOT / '.runtimes/melo-source'))
        torch.set_num_threads(threads)
        torch.set_num_interop_threads(1)
        from melo.text import korean, cleaned_text_to_sequence
        from melo.commons import intersperse
        from g2pkk import G2p
        from mecab import MeCab

        class LocalG2p(G2p):
            # Upstream tries to install eunjeon at runtime on Windows. Use an
            # already-installed Windows wheel with the same POS API instead.
            def check_mecab(self):
                pass

            def get_mecab(self):
                return MeCab()

        korean.g2p_kr = LocalG2p()
        self.korean, self.convert, self.intersperse = korean, cleaned_text_to_sequence, intersperse
        self.torch, self.np = torch, np
        config = json.loads((directory / 'config.json').read_text())
        self.rate = config['data']['sampling_rate']
        self.speed = value['speed']
        self.speaker = config['data']['spk2id'][value['speaker']]
        self.symbols = {symbol: i for i, symbol in enumerate(config['symbols'])}
        self.onnx = None
        if value.get('model_file') == 'model.onnx':
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            options.add_session_config_entry('session.intra_op.allow_spinning', '0')
            self.onnx = ort.InferenceSession(str(directory / 'model.onnx'), sess_options=options,
                                             providers=['CPUExecutionProvider'])
        else:
            from melo.models import SynthesizerTrn
            self.model = SynthesizerTrn(len(config['symbols']), config['data']['filter_length'] // 2 + 1,
                config['train']['segment_size'] // config['data']['hop_length'],
                n_speakers=config['data']['n_speakers'], num_tones=config['num_tones'],
                num_languages=config['num_languages'], **config['model']).cpu().eval()
            checkpoint = torch.load(directory / 'checkpoint.pth', map_location='cpu', weights_only=True)
            self.model.load_state_dict(checkpoint['model'], strict=True)
            del checkpoint
        self.tokenizer = AutoTokenizer.from_pretrained(directory / 'bert', local_files_only=True)
        self.bert = AutoModelForMaskedLM.from_pretrained(directory / 'bert', local_files_only=True,
                                                        use_safetensors=False).cpu().eval()

    def synthesize(self, text):
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError('Invalid Melo text')
        torch, np = self.torch, self.np
        audio = []
        total = 0
        # Sentence boundaries bound CPU work without cutting words or changing pitch.
        sentences = [part.strip() for part in re.split(r'(?<=[.!?])\s+|\n+', text) if part.strip()]
        for sentence in sentences:
            if len(sentence) > 250:
                raise ValueError('Melo 안내는 문장당 250자 이하로 나눠 주세요.')
            norm = self.korean.text_normalize(sentence)
            phones, tones, word2ph = self.korean.g2p(norm)
            phones, tones, langs = self.convert(phones, tones, 'KR', self.symbols)
            phones, tones, langs = [self.intersperse(v, 0) for v in (phones, tones, langs)]
            word2ph = [n * 2 for n in word2ph]
            word2ph[0] += 1
            with torch.inference_mode():
                inputs = self.tokenizer(norm, return_tensors='pt')
                if inputs['input_ids'].shape[-1] != len(word2ph):
                    raise ValueError('Melo tokenizer / phoneme alignment mismatch')
                features = self.bert(**inputs, output_hidden_states=True).hidden_states[-3][0]
                features = torch.repeat_interleave(features, torch.tensor(word2ph), dim=0).T
                count = len(phones)
                if features.shape[-1] != count:
                    raise ValueError('Melo BERT alignment mismatch')
                if self.onnx:
                    part = self.onnx.run(None, {
                        'phones': np.array([phones], dtype=np.int64), 'lengths': np.array([count], dtype=np.int64),
                        'tones': np.array([tones], dtype=np.int64), 'languages': np.array([langs], dtype=np.int64),
                        'features': features.unsqueeze(0).numpy(),
                        'length_scale': np.array([1 / self.speed], dtype=np.float32),
                    })[0][0, 0].astype('<f4')
                else:
                    result = self.model.infer(torch.tensor([phones]), torch.tensor([count]),
                        torch.tensor([self.speaker]), torch.tensor([tones]), torch.tensor([langs]),
                        torch.zeros(1, 1024, count), features.unsqueeze(0),
                        sdp_ratio=.2, noise_scale=.6, noise_scale_w=.8, length_scale=1 / self.speed)[0][0, 0]
                    part = result.cpu().numpy().astype('<f4')
            total += len(part)
            if not np.isfinite(part).all() or total > self.rate * 120:
                raise ValueError('Invalid or oversized Melo output')
            audio.extend((part, np.zeros(int(self.rate * .05 / self.speed), dtype='<f4')))
        return np.concatenate(audio), self.rate


def main():
    from speech_protocol import reserve_protocol_stdout
    protocol = reserve_protocol_stdout()
    engine = None
    for raw in sys.stdin.buffer:
        try:
            if len(raw) > 65536:
                raise ValueError('Melo request too large')
            request = json.loads(raw)
            if engine is None:
                engine = KoreanMelo(request['profile'], request['threads'])
                result = {'ready': True}
            else:
                samples, rate = engine.synthesize(request['text'])
                result = {'samples': base64.b64encode(samples.tobytes()).decode('ascii'), 'rate': rate}
        except Exception as exc:
            result = {'error': str(exc)}
        print(json.dumps(result), file=protocol, flush=True)


if __name__ == '__main__':
    main()
