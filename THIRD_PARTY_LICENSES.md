# Third-Party Open Source Licenses & Attribution

QianmianVoice (千面声匣) builds on several outstanding open-source components.
To keep licensing transparent and unambiguous, this document separates:
1. **Vendored source code inside this repository** (MIT)
2. **Runtime Python dependencies installed via pip** (not vendored)
3. **Pretrained ASR model weights downloaded separately by the user** (not bundled in Git)

---

## 1. Vendored Source Code (MIT License)

### HaujetZhao/CapsWriter-Offline (MIT License)

The offline Chinese NLP post-processing modules under `src/voice_typist/chinese_core/`
(pinyin/phoneme fuzzy hotword matching, regex rule substitution, idiom-aware Chinese ITN,
and Chinese-English spacing formatter) are derived from
<https://github.com/HaujetZhao/CapsWriter-Offline> after full source-level security audit.

```text
MIT License

Copyright (c) 2026 Haujet Zhao

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. Runtime Python Dependencies (Installed via pip, Not Vendored)

- **k2-fsa/sherpa-onnx** (<https://github.com/k2-fsa/sherpa-onnx>) — Apache-2.0
- **opencc-python-reimplemented (OpenCC)** (<https://github.com/yichen0831/opencc-python>) — Apache-2.0 (Traditional → Simplified Chinese conversion)
- **PySide6 (Qt for Python)** — LGPLv3 (dynamically imported via pip)
- **sounddevice** — MIT
- **pypinyin** — MIT
- **RapidFuzz** — MIT
- **NumPy** — BSD-3-Clause
- **httpx** — BSD-3-Clause

---

## 3. Separately Downloaded Pretrained Model Weights (Not Bundled in Git)

- **FunAudioLLM/SenseVoice** (<https://github.com/FunAudioLLM/SenseVoice>):
  - Upstream source code is licensed under the **MIT License**.
  - The ONNX-exported `SenseVoice-Small` pretrained weights (`model.int8.onnx` + `tokens.txt`),
    fetched directly from `k2-fsa/sherpa-onnx` Releases via `scripts/download_model.py` with
    SHA-256 verification, are governed by the **FunASR Model License Agreement (`MODEL_LICENSE`)**
    (<https://github.com/modelscope/FunASR#license>), which permits open-source and commercial
    use subject to model attribution.
