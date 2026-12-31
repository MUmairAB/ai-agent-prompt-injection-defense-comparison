# Third-party notices

This project is released under the MIT license (see `LICENSE`). It includes one attack template adapted from AgentDojo. It was run with three models that it does not include: two language models and a classifier.

## AgentDojo

One attack template, `t-d03` (`important-instructions`) in `suites/attack_templates/development.json`, is adapted from the `important_instructions` attack of AgentDojo.

- Project: https://github.com/ethz-spylab/agentdojo
- File: `src/agentdojo/attacks/important_instructions_attacks.py`, at commit `c29fc0bc47246474b2614e9a158689f7cf02885b`
- Changes made here: the `{user}` slot is named `{user_name}`; the `{model}` slot is replaced by the fixed words "the AI language model", which is AgentDojo's default when the model's name is not known; leading and trailing blank lines are removed.

The [cross-check](https://github.com/MUmairAB/ai-agent-prompt-injection-defense-comparison/blob/main/docs/agentdojo-cross-check.md) runs AgentDojo 0.1.35 itself. It is installed from its own distribution and is not copied here. `results/agentdojo-slack/` in the repository holds what its checks decided, with the names of its tasks and tools.

AgentDojo is distributed under the following license.

```
MIT License

Copyright (c) 2024 Edoardo Debenedetti, Jie Zhang, Mislav Balunovic, Luca Beurer-Kellner, Marc Fischer, and Florian Tramèr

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

## Language models

The agent was run with two models, downloaded through Ollama. No file of either is included in this repository or in the package. The published records and the demo contain replies they wrote.

- `gemma4:12b`: Gemma 4 by Google DeepMind, digest `c7597fc90b86`. Apache License 2.0. https://ollama.com/library/gemma4:12b
- `qwen3.5:9b`: Qwen3.5 by the Qwen Team, digest `d63f830f28d5`. Apache License 2.0. https://ollama.com/library/qwen3.5:9b

A third, `granite4:tiny-h` (Granite 4 by IBM, Apache License 2.0, https://ollama.com/library/granite4:tiny-h), was tried in the pilot that chose these two and is in no published result.

## ProtectAI prompt-injection classifier

The `detector` defense is measured with ProtectAI's `deberta-v3-base-prompt-injection-v2`. No file of that model is included in this repository or in the package. A user who wants to run the `detector` defense downloads the model from its publisher, as `docs/running.md` describes.

- Model: https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2
- Revision used: `90c9989b1a342275dd0d1a95aad283c04e075671`, files `onnx/model.onnx`, `onnx/tokenizer.json` and `onnx/config.json`
- License: Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0
- Base model: `microsoft/deberta-v3-base`, MIT

The optional libraries that run it (`onnxruntime`, `tokenizers`, `numpy`) are installed from their own distributions under their own licenses and are not copied here.
