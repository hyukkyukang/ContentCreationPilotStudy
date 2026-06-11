# GPT Image 2 Reference Ablation

This experiment compares `gpt-image-2` at `quality="high"` in two conditions:

1. `text_only`: a detailed prompt with no image input.
2. `reference_aided`: the exact same task prompt plus one similar reference image and one shared reference instruction.

The cases live in `experiments/ablation_cases.json`. Reference images are public web images with source pages and license notes in the manifest. The gear-pump case uses a local SVG/PNG derivative because the original Wikimedia image was throttled during setup; the original source page and license note are still recorded in the manifest.

The reference arm appends the same instruction to every case:

```text
Use the attached image as a visual reference for structure, layout, proportions, material appearance, and domain-specific visual details while following the prompt. Do not copy any visible watermark, caption, logo, or readable source text.
```

## Setup

```bash
python -m pip install -r requirements.txt
export OPENAI_API_KEY="..."
```

## Download Reference Images

```bash
python experiments/gpt_image2_ablation.py --mode download
```

Downloaded references are stored in `data/reference_images/`.

Case 10 uses the already-rendered local file:

```text
data/reference_images/10_gear_pump_exploded_diagram_ref01.png
```

## Dry Run

```bash
python experiments/gpt_image2_ablation.py --dry-run
```

This writes a run manifest under `outputs/gpt_image2_ablation/` without calling the OpenAI API.

## Generate One Case

```bash
python experiments/gpt_image2_ablation.py \
  --case 02_schlenk_line \
  --samples-per-condition 1
```

## Generate All Cases

```bash
python experiments/gpt_image2_ablation.py --samples-per-condition 1
```

Outputs are written as:

```text
outputs/gpt_image2_ablation/<run_id>/<case_id>/text_only/sample_01.png
outputs/gpt_image2_ablation/<run_id>/<case_id>/reference_aided/sample_01.png
```

## Notes

- `reference_aided` uses the Image API edit endpoint with `model="gpt-image-2"`.
- The manifest default is `quality="high"` and `size="1024x1024"`.
- `case_metadata.json` stores both prompts used for each generated case.
- Increase `--samples-per-condition` if you want repeated stochastic samples for a more stable comparison.
