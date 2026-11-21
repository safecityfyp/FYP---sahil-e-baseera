# SafeCity CH3–CH10 handoff pilot

Local model: Qwen3-VL-2B-Instruct, Q8_0, through llama.cpp. The shortlisting baseline uses normalized connector zones, the track's movement when available, and an edge-to-edge window of -3 to 8 seconds.

- Timing picks on selected known positives: **13/13**.
- Correct unique VLM links: **11/13**, with **2** abstentions.
- Abstentions on constructed mismatched-vehicle probes: **2/2**.
- Wrong-direction cases excluded by the zone gate: **1/1**.
- Mean local VLM request time across 18 comparisons: **0.58 s**.

The positives were chosen from visible, reviewable crossings. The mismatched-vehicle probes were constructed for this pilot outside the timing shortlist. These counts describe the pilot cases. Edge gaps use the last and first saved crops, approximate camera-overlay alignment, and one-second overlay resolution. The prompts ask the model to ignore plate text.

| Case | Track queried | Expected CH/track | Timing pick | VLM pick |
| --- | --- | --- | ---: | ---: |
| alto | CH10 #5 | CH3 #129 | 129 | 129 |
| white_black_roof | CH3 #343 | CH10 #123 | 123 | 123 |
| blue_hatch | CH3 #301 | CH10 #91 | 91 | 91 |
| white_sunroof | CH3 #116 | CH10 #33 | 33 | 33 |
| dark_suv | CH3 #102 | CH10 #45 | 45 | Abstained |
| dark_mp_v | CH3 #469 | CH10 #194 | 194 | 194 |
| white_hatch | CH3 #631 | CH10 #274 | 274 | Abstained |
| beige_sedan | CH3 #760 | CH10 #336 | 336 | 336 |
| white_sedan | CH3 #1011 | CH10 #411 | 411 | 411 |
| maroon_sedan | CH3 #1504 | CH10 #562 | 562 | 562 |
| black_crossover | CH10 #150 | CH3 #428 | 428 | 428 |
| late_black_suv | CH3 #3070 | CH10 #1154, 1155 | 1154 | 1155 |
| cultus | CH10 #2908 | CH3 #8618 | 8618 | 8618 |
| alto_without_match | CH10 #5 | No match | - | Abstained |
| white_roof_lookalike | CH3 #343 | No match | - | Abstained |
| alto_wrong_way | CH3 #129 | No match | - | Abstained |

The Evidence folder contains the comparison images. results.json contains candidate gaps, model verdicts and reasons. The replay boxes come from sampled crop observations.

## Higher-detail check

With a 1,024-token image minimum, the local VLM linked 12 of 13 reviewed crossings correctly and abstained on both constructed mismatched-vehicle probes. It recovered two cases missed in the default run and abstained on the maroon sedan. This is an exploratory comparison on the same cases. See ImageDetailCheck/results.json for the individual results. The replay files use the original run.

The prompts ask the VLM to ignore plate text. Plates remain visible in some input crops, and the model mentioned one in a rationale. The accuracy figures therefore describe this pilot with its original crop images.
