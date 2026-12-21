# ClawArena adapter

This plugin registers `docket` with the [official ClawArena plugin system](https://github.com/aiming-lab/ClawArena/blob/630efd8a0d1dc8189718226c7da158cbe4c2fe64/ClawArena/docs/plugin.md). The bridge uses the native data handler, session log and history reader. ClawArena retains control of updates, question types, formatting, feedback, scoring and report generation.

## Run a synthetic check

Use CPython 3.12. Install ClawArena's dependencies in a separate environment. The examples below assume a copy of the upstream repository at revision `630efd8a0d1dc8189718226c7da158cbe4c2fe64`, with the DocketLab repository as the current working directory. You can run directly from the ClawArena source tree.

~~~sh
ARENA=/work/ClawArena/ClawArena
export PYTHONPATH="$PWD:$ARENA/src"
export PYTHONDONTWRITEBYTECODE=1
python -m pip install pandas scipy pyyaml pydantic google-genai httpx
python -m unittest discover -s tests -p 'test*bridge*.py' -v
~~~

The CLI integration tests generate two small scenes in a temporary directory with a fake solver. The fixture deliberately answers one multiple-choice question incorrectly. The official `run` and the separate `infer`, `resume-infer`, `score` and `report` commands each account for 4 rounds and 60 synthetic tokens. The expected 75% task completion rate checks that an incorrect answer remains incorrect. No model or benchmark examples are needed for these tests. Check that the native tests ran, since they skip when ClawArena is absent.

## Prepare a run

Use a disposable checkout in an environment without personal files, cloud credentials or unrelated services. ClawArena executes benchmark-supplied evaluation commands in the workspace. A Python path check cannot sandbox arbitrary Python or shell code. Use OS isolation and allow only the required local model endpoint.

The working dataset must contain the unmodified `tests.json`, the `eval/` tree and the complete `clawarena-native/` tree. Use a clean directory with a public-safe absolute path. The CLI writes working copies inside the dataset. It also includes absolute paths to the questions in the raw inference records.

~~~sh
DATA=/work/data/clawarena
OUT=/work/results
python -m bridge.prepare "$DATA/tests.json"
CFG="$DATA/tests.docket.json"
python -m clawarena.cli check -d "$CFG" -f docket -p bridge/plugin.py
~~~

The original configuration omits the custom framework key. In this upstream revision, [check](https://github.com/aiming-lab/ClawArena/blob/630efd8a0d1dc8189718226c7da158cbe4c2fe64/ClawArena/src/clawarena/core/check.py#L48-L55) and [inference](https://github.com/aiming-lab/ClawArena/blob/630efd8a0d1dc8189718226c7da158cbe4c2fe64/ClawArena/src/clawarena/core/infer.py#L60-L68) both require the mapping even after plugin registration. The companion file adds only `frameworks.docket.manifest = "clawarena-native/manifest.json"`. The preparer verifies equality of all other configuration fields, leaves the source file in place and prints three SHA-256 digests. It refuses a conflicting companion file. Keep the digests and disclose this mapping in any submission. Verify that the check passed and did not skip the adapter. The maintainers decide whether a submitted configuration qualifies.

## Execute and reconcile

Set the model ID to the actual local model alias. The example uses the loopback default. Choose a new output directory and a timeout appropriate to the machine. Upstream creates a timestamped subdirectory if the output directory already contains files.

~~~sh
python -m clawarena.cli run -d "$CFG" -f docket -p bridge/plugin.py \
  -c 1 -r 1 -T 300 --provider openai --model-id qwen35-9b-q4 \
  --api-base http://127.0.0.1:18761/v1 -o "$OUT"
python -m bridge.audit "$OUT/docket" --question-root "$DATA/eval"
~~~

The audit checks that the 12 scenarios and 337 rounds have matching inference and scoring paths, then reconciles per-round usage and the report total. It reads the CLI files without rewriting them. Its invocation failures count solver errors and timeouts separately from ordinary wrong answers. Investigate any failures or rounds without receipts. The tool cannot count a model call that never returned usage or independently verify a provider's token accounting. Compare the aggregate against local request diagnostics where available.

The adapter calls `async def solve(task: Task) -> str` in `docket.agent`. See [the frozen contract](contract.py). The task contains only the current query, the current scene's workspace directory, visible earlier main-session turns, registered history transcripts, the configured model ID, the local endpoint, the timeout and a usage callback. The current message already carries any feedback the CLI supplied. The solver should call `task.record(prompt_tokens, completion_tokens)` for every completed model request, including repairs. OpenAI-compatible prompt totals count cached input, so the separate `cacheRead` field stays zero. Using one attempt per round avoids the upstream retry loop retaining only the last attempt's receipts.

The bridge appends the real user message and final assistant answer to the active native log. It records the CLI's standalone trailing feedback as a message without invoking the model. The upstream mixed-type feedback builder can omit a previous question's feedback. The adapter preserves that behavior.

## Recovery and publication

For a clean interruption between rounds, pass the matching private state and workspace directories from the run. Both live below `$DATA/clawarena-native/work` and share a timestamp suffix. Use copies from the same invocation. The bridge keeps only the model name and normalized loopback endpoint in a run-local `.docket-model.json` outside the scene directories. Resume copies the supplied state and workspace into a new work directory.

~~~sh
python -m clawarena.cli resume-infer -d "$CFG" -f docket -p bridge/plugin.py \
  -o "$OUT/docket/infer" -S "$STATE" -W "$WORKSPACES" -c 1 -r 1 -T 300
python -m clawarena.cli score -d "$OUT/docket/infer" -o "$OUT/docket/scoring"
python -m clawarena.cli report -d "$CFG" -s "$OUT/docket/scoring" -o "$OUT/docket/report"
python -m bridge.audit "$OUT/docket" --question-root "$DATA/eval"
~~~

The native runner considers any readable completed record present and does not roll back a partially written workspace. After a mid-round interruption, duplicated updates or a changed model configuration, start a fresh run. Preserve the original artifacts for diagnosis.

Follow the [upstream submission guide](https://github.com/aiming-lab/ClawArena/blob/630efd8a0d1dc8189718226c7da158cbe4c2fe64/ClawArena/docs/submit-to-leaderboard.md). Only the raw `infer/`, `scoring/` and `report/` directories belong in a result submission. Inspect their contents for private paths, credentials and inappropriate excerpts before publishing. If a path or other sensitive value has leaked, rerun in a clean environment. Never edit a recorded answer, score or report to prepare it for publication.
