# Sources and attribution

Model Lens source code is distributed under the [MIT licence](LICENSE). External datasets and software retain their own terms.

## Bike Sharing

[Hadi Fanaee-T, Bike Sharing (2013), UCI Machine Learning Repository](https://doi.org/10.24432/C5W894). The [UCI dataset page](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset) identifies [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/) as its licence.

[examples/bikeshare/daily.csv](examples/bikeshare/daily.csv) is a reduced extract of day.csv. We selected eight columns, standardised line endings and preserved all 731 rows. The source counts and data reproduced in example reports remain subject to CC BY 4.0. The authors and repository have not endorsed this use.

## Workplace example

The English-language messages, routing labels and topic terms are original synthetic examples. The catalogue links to public information maintained by the [Fair Work Ombudsman](https://www.fairwork.gov.au/). Only links are supplied. No agency page text, images, logos or other licensed material are included. The [website copyright statement](https://www.fairwork.gov.au/website-information/copyright) governs reuse of its materials. This project is independent and provides no legal advice or official determination.

## Recorded model responses

The [workplace](examples/workplace/recordings/) and [directory](examples/directory/) examples contain short responses produced locally by [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF), Q4_K_M, using [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171). Prompts and synthetic records were prepared for this project. The model weights ([Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/blob/main/LICENSE)) and inference runtime ([MIT](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE)) are separate downloads. Model Lens distributes neither.

Runtime dependencies are declared in [pyproject.toml](pyproject.toml). The offline report uses local styles, original icons, system fonts and JavaScript included with Model Lens.
