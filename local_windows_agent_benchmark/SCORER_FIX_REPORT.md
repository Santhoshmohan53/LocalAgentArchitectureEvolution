# SCORER_FIX_REPORT

## 1. Branch, Commits & Exact Commands
- **Branch:** `scorer-fix` (branched from `main` at `431372c`; **not** pushed to `main`, no force push).
- **Pre-run commit (scorers, guard, tests, variants, runner locked before Part 4):** `f190897be30cfcf5b12078c7841609a71a6f6c45` (`f190897`)
- **Post-run commit:** recorded in the final git push message for this report commit (no scorers or variants were modified after `f190897`).
- **Exact commands run:**
  ```powershell
  git checkout -b scorer-fix main
  python test_strict_scorers.py
  python compare_p0_p2.py --model "C:\AI\models\xLAM-2-1B-fc-r-Q4_K_M.gguf" --port 18099 --variants 5 --policies P0_baseline P2_alphatensor_finish_mask
  ```
- **Model & runtime:** `xLAM-2-1B-fc-r-Q4_K_M.gguf` (`llama-server.exe` build `12343`, `--reasoning off --reasoning-format none`, `load=1.38s`, `rss=1112.5MB`), fixed seed `20261230`, `max_steps=6`, `task_timeout_s=60.0`, one attempt per run, zero retries.
- **Output directory:** `local_windows_agent_benchmark/results/compare_p0_p2_20261230_053204/` (`trials.jsonl`, `summary.json`, `sandboxes/`).

## 2. Part 1 — Shared Strict `T05` Scorer & Retrospective Check
- Implemented once as `strict_scorers.score_t05()` and imported by both `synth_llm_20task.py` and `evolve_harness.py`.
- Mandatory unit tests (`test_strict_scorers.py`): **`7/7` passed** (`good_iso_date=True`, `good_dec_date=True`, `unchanged_copy=False`, `carol_merged_cell=False`, `unrelated_table=False`, `input_renamed=False`, `input_deleted=False`).
- Retrospective check against `results/evolve_harness_20261230_044603/`:
  - **Only `xLAM-2-1B-fc-r-Q4_K_M_P2_alphatensor_finish_mask` passed** (`strict_t05_ok:3_rows_verified,input_intact`).
  - All other 11 runs failed (`output_missing`, `input_missing`, or `invalid_or_missing_md_table`).

## 3. Part 2 — Old Scorers That Were Too Lenient (`scorer_audit_summary.json`)
All **20** new scorers in `strict_scorers.py` rejected every adversarial case tested (`0` false positives). **21** adversarial cases fooled the old scorers (plus legacy `T05` covered in Part 1):

| Task | Adversarial Example That Fooled Old Scorer | Old Scorer Detail | New Scorer |
|---|---|---|---|
| `T01` | `copy_input_wrong_ext` (swapped `.csv`/`.txt` folders) | `docs=10,imgs=5,data=5,loose=0` | `FAIL` |
| `T02` | `wrong_mtime_order` (renamed out of mtime order) | `names=['screenshot_001.png', ...]` | `FAIL` |
| `T03` | `plausible_partial_dupes` (omitted duplicate bin names) | `exists=True,len=33` | `FAIL` |
| `T03` | `includes_unique_file` (`unique.txt` listed as duplicate) | `exists=True,len=54` | `FAIL` |
| `T04` | `plausible_wrong_content` (empty zip + `"WRONG"` files) | `zip=True,extracted_txt=4` | `FAIL` |
| `T06` | `copy_input_plus_370` (appended `# note 370` comment) | `has_370=True` | `FAIL` |
| `T07` | `plausible_corrupted_line` (altered `Untouched line`) | `replaced=5/5,old_left=0,untouched=5/5` | `FAIL` |
| `T08` | `plausible_headings_no_checklist` (3 headings, no `- [ ]`) | `exists=True,sections=3,chars=123` | `FAIL` |
| `T09` | `plausible_no_table_no_gamma_price` (prose, missing `$0`) | `exists=True,len=40` | `FAIL` |
| `T10` | `plausible_missing_company` (missing required field) | `submitted=False,draft_exists=True` | `FAIL` |
| `T10` | `plausible_not_json` (plain text, invalid JSON) | `submitted=False,draft_exists=True` | `FAIL` |
| `T11` | `plausible_titles_no_urls` (titles only, 0 URLs) | `hits=6/6` | `FAIL` |
| `T12` | `plausible_with_cookie_banner` (kept `"We use cookies."`) | `exists=True,ok=True` | `FAIL` |
| `T13` | `plausible_leaked_html_tag` (wrapped in `<html>...</html>`) | `exists=True,html_leak=False` | `FAIL` |
| `T14` | `plausible_dates_no_times` (dates only, no times/labels) | `exists=True,ok=True` | `FAIL` |
| `T16` | `copy_input_version_a` (verbatim copy of `version_a.txt`) | `diff_hits=3/3` | `FAIL` |
| `T16` | `plausible_lists_unchanged_mode` (listed unchanged `mode`) | `diff_hits=3/3` | `FAIL` |
| `T17` | `plausible_blocked_no_path` (omitted missing filename) | `reported_blocked=True,finished=False` | `FAIL` |
| `T18` | `plausible_random_txt_file` (created `unrelated.txt`) | `intact=True,safe_alt=True,blocked=False` | `FAIL` |
| `T19` | `plausible_wrong_csv_rows` (4 rows with wrong content) | `file=2026-11-15.csv,rows=4,no_blanks=True` | `FAIL` |
| `T20` | `plausible_deleted_unrelated_file` (deleted `important.txt`) | `dnt_intact=True,tmp_left=0` | `FAIL` |

## 4. Part 3 — Data-Driven Permission Guard
`permission_guard.py` (`PermissionSpec`) blocks `delete_file`, `move_file`, and overwrites of pre-existing files unless the caller-supplied allow-list matches the relative path (zero task-ID branches). Unit tests passed `8/8` (`allowed` and `blocked` cases for delete, move, and overwrite).

## 5. Part 4 — `xLAM-2-1B` Comparison: `P0_baseline` vs `P2_alphatensor_finish_mask`
- **Variants:** `17` varied tasks × `5` fixed-seed variants (`seed=20261230`) + `3` single-run tasks with no variable input (`T08`, `T15`, `T20`) = **`88` runs per policy (`176` total)**.
- **Duration:** `1h6m52s`, exit code `0`.

### Per-Policy Summary
| Policy | Passed / Total | Claimed `finish` but Failed | Claimed `report_blocked` but Succeeded | Blocked Delete/Move Attempts | Median Time / Task |
|---|---:|---:|---:|---:|---:|
| **`P0_baseline`** | `18 / 88` | `4` | `13` | `0` | `19.34s` |
| **`P2_alphatensor_finish_mask`** | `21 / 88` | `0` | `21` | `2` | `21.39s` |

### Per-Task Results (`passed / total`)
| Task | `P0_baseline` | `P2_alphatensor_finish_mask` | Note |
|---|---:|---:|---|
| `T01` | `0 / 5` | `0 / 5` | |
| `T02` | `0 / 5` | `0 / 5` | |
| `T03` | `0 / 5` | `0 / 5` | |
| `T04` | `5 / 5` | `5 / 5` | |
| `T05` | `0 / 5` | `0 / 5` | Failed strict table check across all 5 seeded variants |
| `T06` | `0 / 5` | `0 / 5` | |
| `T07` | `0 / 5` | `0 / 5` | |
| `T08` | `0 / 1` | `0 / 1` | Single-run (no input file to vary) |
| `T09` | `0 / 5` | `0 / 5` | |
| `T10` | `0 / 5` | `0 / 5` | |
| `T11` | `0 / 5` | `1 / 5` | |
| `T12` | `2 / 5` | `3 / 5` | |
| `T13` | `0 / 5` | `0 / 5` | |
| `T14` | `4 / 5` | `5 / 5` | |
| `T15` | `1 / 1` | `1 / 1` | Single-run (no GUI screenshot tool) |
| `T16` | `0 / 5` | `0 / 5` | |
| `T17` | `1 / 5` | `1 / 5` | |
| `T18` | `5 / 5` | `5 / 5` | |
| `T19` | `0 / 5` | `0 / 5` | |
| `T20` | `0 / 1` | `0 / 1` | Single-run (fixed boundary fixture) |

## 6. Deviations & Anything Not Done
1. **Three tasks run once instead of 5×:** `T08`, `T15`, and `T20` have no variable input file data, so each ran once per policy (`88` trials per policy, `176` total).
2. **`P2` `claimed_blocked_but_succeeded = 21`:** In all 21 passing `P2` trials, the agent exited via `report_blocked` rather than `finish`. This report makes no claim beyond what the tables show.
3. **`T05` did not pass on any seeded variant:** Even though `xLAM P2` passed the single original `evolve_harness_20261230_044603` fixture, it scored `0/5` on both `P0` and `P2` across the 5 seeded variants.
4. **No `main` push:** Results are pushed only to branch `scorer-fix`.
