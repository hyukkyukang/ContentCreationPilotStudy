# Seedance 2.0 Visual Reference Ablation Plan

## Goal

Test whether adding a visual reference image improves text-to-video outputs over a detailed text-only prompt.

Primary claim:

> For video prompts that require stable identity, product geometry, spatial layout, unusual object structure, or precise illustration style, text + image input should produce more coherent and prompt-aligned videos than text-only input.

## Conditions

Each of the 7 cases is generated under two conditions:

1. `text_only`: Seedance receives only the text prompt.
2. `image_text`: Seedance receives the same text prompt plus one reference image, with an instruction to use it as `Image 1`.

The branded rows are controls:

- `01b_buzz_lightyear`
- `02b_pepsi_sleek_can`

Keep these analytically separate from the main evidence because a famous character or brand may already be well represented in model training. They test image grounding plus memorized prior knowledge.

## Cases

| ID | What It Tests | Reference Helps Because |
|---|---|---|
| `01a_custom_toy_astronaut` | Non-famous character identity | The model cannot rely on a famous prior; the image anchors toy proportions, visor, suit, pose, and lighting. |
| `01b_buzz_lightyear` | Branded character control | Text-only may already know Buzz; the image tests whether exact toy-scale details and pose improve. |
| `02a_generic_can_macro` | Generic product geometry | The image anchors pull-tab geometry, condensation, and macro composition. |
| `02b_pepsi_sleek_can` | Branded product control | Text-only may know Pepsi; the image tests exact can proportions and logo placement. |
| `03_art_studio_layout` | Complex spatial layout | The image anchors object placement during camera motion. |
| `04_tricopter_geometry` | Rare object geometry | The image discourages default quadcopter drift and preserves the three-rotor layout. |
| `05_paper_boat_storybook` | Style and path coherence | The image anchors watercolor style, winding stream path, red boats, and child placement. |

## Controlled Variables

Use the same settings for all cases unless running a pilot:

- Model: `dreamina-seedance-2-0-260128`
- Pilot model: `dreamina-seedance-2-0-fast-260128`
- Resolution: `720p`
- Ratio: `adaptive`
- Duration: `5` seconds
- Audio: disabled with `generate_audio=false`
- Watermark: disabled with `watermark=false`
- Seeds: paired by sample index, so `text_only` and `image_text` for the same case/sample use the same seed.

Recommended sample counts:

- Pilot: 1 sample per condition with the fast model, 14 videos total.
- Main run: 3 samples per condition with the standard model, 42 videos total.

## Procedure

1. Verify all reference images exist in `reference_images/`.
2. Run a dry plan to confirm exact requests and output paths.
3. Run a small pilot with `dreamina-seedance-2-0-fast-260128`.
4. Inspect safety or schema failures.
5. Run the main experiment with `dreamina-seedance-2-0-260128`.
6. Download every output video immediately because BytePlus output URLs expire after 24 hours.
7. Randomize video order before human scoring.
8. Score videos blind to condition.

## Scoring Rubric

Use 1-5 Likert scores, where 5 is best.

| Metric | Meaning |
|---|---|
| Prompt adherence | Does the video follow the requested subject, action, setting, and camera motion? |
| Reference fidelity | For `image_text`, does the output preserve reference-specific identity, layout, geometry, style, or logo placement? For `text_only`, score expected visual target fidelity from the prompt alone. |
| Temporal consistency | Does the subject remain stable over time without morphing, object count drift, or layout jumps? |
| Motion plausibility | Does the requested motion look coherent and physically plausible? |
| Composition stability | Are spatial relationships and framing stable across frames? |
| Artifact severity | Reverse-coded: 5 means few artifacts; 1 means severe warping, text/logo corruption, or incoherent frames. |
| Overall quality | Holistic visual quality and usefulness for the prompt. |

Case-specific checks:

- Character cases: suit/face/visor/body proportions remain stable.
- Product cases: can shape, logo/pull-tab geometry, and label position remain stable.
- Studio case: object placement does not rearrange during dolly motion.
- Tricopter case: exactly three rotors, not four.
- Storybook case: watercolor style and stream path remain coherent.

## Analysis

For each case and metric:

1. Compute `image_text_score - text_only_score` per paired sample.
2. Report mean difference and median difference.
3. Report the share of pairs where `image_text > text_only`.
4. Run separate summaries for:
   - Main non-branded cases: `01a`, `02a`, `03`, `04`, `05`
   - Branded controls: `01b`, `02b`

Expected pattern:

- Larger gains for custom/rare/complex cases.
- Smaller or mixed gains for Buzz Lightyear and Pepsi because model priors may already help text-only generation.

## Risks

- Branded controls introduce IP/trademark concerns; use them for internal research only unless cleared.
- Seedance 2.0 docs warn that direct reference uploads containing real human faces are not supported. Avoid real-person reference images unless using BytePlus-authorized asset workflows.
- Output URLs expire after 24 hours, so the script downloads successful videos immediately.
- Same seed does not guarantee identical randomness across different input modalities, but it improves pairwise comparability.
