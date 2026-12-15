| Design | Patterns | Zone source | Inputs | Scans | FAs | List entries | Levels | Scan time (4 µs gate) | Test | Unseen fonts | Chip simulation |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hand_step1 | 22 | none (step 1) | 12 | 1 | 1221 | 19997 | 73 | 50 ms | 74.2 % | 64.7 % | 36/36 counts exact, answer = model 36/36 |
| step1_guided | 21 | none (step 1) | 12 | 1 | 1197 | 19636 | 73 | 50 ms | 74.4 % | 64.7 % | 36/36 counts exact, answer = model 36/36 |
| hand_step2 | 22 | chip (2 scans) | 12 | 2 | 2459 | 41323 | 82 | 171 ms | 94.0 % | 87.4 % | 36/36 counts exact, answer = model 36/36 |
| hand_step2 | 22 | sensor lines | 15 | 1 | 2467 | 41853 | 73 | 85 ms | 94.0 % | 87.4 % | 36/36 counts exact, answer = model 36/36 |
| step2_guided | 11 | chip (2 scans) | 12 | 2 | 1404 | 24159 | 81 | 115 ms | 93.0 % | 85.1 % | 36/36 counts exact, answer = model 36/36 |
| step2_guided | 11 | sensor lines | 15 | 1 | 1412 | 24841 | 72 | 58 ms | 93.0 % | 85.1 % | 36/36 counts exact, answer = model 36/36 |
| step2_scratch | 5 | chip (2 scans) | 12 | 2 | 1224 | 23824 | 81 | 114 ms | 94.1 % | 85.4 % | 36/36 counts exact, answer = model 36/36 |
| step2_scratch | 5 | sensor lines | 15 | 1 | 1232 | 24031 | 73 | 57 ms | 94.1 % | 85.4 % | 36/36 counts exact, answer = model 36/36 |
| step2_scratch_97 | 5 | chip (2 scans) | 12 | 2 | 1240 | 23704 | 81 | 114 ms | 96.8 % | 86.8 % | 108/108 counts exact, answer = model 108/108 |
| step2_scratch_97 | 5 | sensor lines | 15 | 1 | 1248 | 23911 | 73 | 56 ms | 96.8 % | 86.8 % | 108/108 counts exact, answer = model 108/108 |

* **hand_step1**: most mixed up (test + unseen fonts, true → read): J → 1 (42), Q → Y (36), I → 1 (33), 8 → 6 (24), M → W (23), 8 → 3 (19), V → Y (18), O → C (16). Weakest characters on the test set: Q 22 %, 8 30 %, 9 31 %, J 34 %, 6 52 %, 0 56 %.
* **step1_guided**: most mixed up (test + unseen fonts, true → read): J → 1 (47), Q → Y (46), I → 1 (34), U → N (19), V → Y (19), O → C (18), Y → V (16), M → N (14). Weakest characters on the test set: Q 14 %, J 29 %, 6 45 %, 8 48 %, 0 52 %, 3 56 %.
* **hand_step2**: most mixed up (test + unseen fonts, true → read): O → 0 (16), J → I (12), I → 1 (8), N → M (8), O → Q (8), 8 → S (8), G → 6 (7), V → W (6). Weakest characters on the test set: 8 85 %, B 85 %, 6 86 %, P 88 %, N 89 %, O 89 %.
* **step2_guided**: most mixed up (test + unseen fonts, true → read): I → 1 (23), Q → 0 (13), G → C (11), L → 1 (11), Z → 2 (11), O → 0 (11), B → 8 (8), 6 → 8 (7). Weakest characters on the test set: G 79 %, 6 80 %, B 82 %, P 85 %, S 88 %, 0 89 %.
* **step2_scratch**: most mixed up (test + unseen fonts, true → read): J → I (24), C → O (16), R → P (12), G → 6 (10), Z → E (9), J → U (8), F → P (8), 0 → O (7). Weakest characters on the test set: J 84 %, 0 85 %, G 86 %, 1 88 %, Z 88 %, 8 89 %.
* **step2_scratch_97**: most mixed up (test + unseen fonts, true → read): L → 1 (24), O → 0 (21), S → 8 (15), 3 → 8 (15), F → P (14), E → 1 (12), C → O (10), R → P (10). Weakest characters on the test set: L 84 %, 6 88 %, 1 90 %, 3 92 %, I 92 %, O 92 %.
