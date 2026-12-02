# Recorded full-suite scores

| Test | Gemma 4 12B | Qwen 3.5 9B |
|---|---:|---:|
| Original non-coding scenarios | 72/100 | 50/100 |
| Simulated agent, unconstrained | 21/30 | 17/30 |
| Simulated agent, JSON-constrained | 27/30 | 18/30 |
| Papers passing every check | 1/6 | 0/6 |
| Delegation, single-pass baseline | 6/10 | 2/10 |

Gemma 4 12B with a Gemma 4 E4B worker answered 4/10 delegation jobs correctly. The saved Qwen manager run contains plans only. An earlier planning note reported 13/30 for the first agent baseline. The saved unconstrained Gemma transcript grades at 21/30.
