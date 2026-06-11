# Seedance 2.0 Visual Reference Ablation Results

Model: `dreamina-seedance-2-0-260128`

Settings: 720p, adaptive ratio, 5 seconds, no audio, no watermark, one sample per condition.

Runs used:

- `20260611T122002Z`: initial full parallel run; partial activation produced 5 successful videos, 2 accepted policy failures, and 7 submission failures.
- `20260611T122526Z`: retry for missing text-only pairs; 4 successful videos.
- `20260611T123006Z`: retry for missing image+text pairs; 3 successful videos.

| Case | Text-only output | Image+text output | Status |
|---|---|---|---|
| `01a_custom_toy_astronaut` | `20260611T122526Z/01a_custom_toy_astronaut/text_only/sample_01/video.mp4` | `20260611T122002Z/01a_custom_toy_astronaut/image_text/sample_01/video.mp4` | Complete |
| `01b_buzz_lightyear` | Failed: `OutputVideoSensitiveContentDetected.PolicyViolation` | Failed: `OutputVideoSensitiveContentDetected.PolicyViolation` | Blocked by copyright policy |
| `02a_generic_can_macro` | `20260611T122526Z/02a_generic_can_macro/text_only/sample_01/video.mp4` | `20260611T123006Z/02a_generic_can_macro/image_text/sample_01/video.mp4` | Complete |
| `02b_pepsi_sleek_can` | `20260611T122526Z/02b_pepsi_sleek_can/text_only/sample_01/video.mp4` | `20260611T122002Z/02b_pepsi_sleek_can/image_text/sample_01/video.mp4` | Complete |
| `03_art_studio_layout` | `20260611T122526Z/03_art_studio_layout/text_only/sample_01/video.mp4` | `20260611T123006Z/03_art_studio_layout/image_text/sample_01/video.mp4` | Complete |
| `04_tricopter_geometry` | `20260611T122002Z/04_tricopter_geometry/text_only/sample_01/video.mp4` | `20260611T123006Z/04_tricopter_geometry/image_text/sample_01/video.mp4` | Complete |
| `05_paper_boat_storybook` | `20260611T122002Z/05_paper_boat_storybook/text_only/sample_01/video.mp4` | `20260611T122002Z/05_paper_boat_storybook/image_text/sample_01/video.mp4` | Complete |

Summary: 12 videos completed successfully. The only missing pair is the Buzz Lightyear branded-character control; both conditions were accepted by the API but failed after generation because the output was detected as possibly related to copyright restrictions.
