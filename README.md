# DocketLab

**An offline document agent that shows which records fit, then checks what it actually wrote.**

A purchase order requests 42 boxes. A signed amendment reduces the count to 34. A delivery log lists two arrivals and a separate shipment for another dock. Can a small local model reconcile them and write a handoff without changing the source records?

[中文说明](README.zh-CN.md) · [Run the example](#try-the-shipping-desk) · [Retrieval study](evaluation/README.md) · [Archive interference](evaluation/interference.md) · [ClawArena plugin](bridge/README.md)

## Try the shipping desk

Use Python 3.11+ in a clean checkout. The standalone program and the retrieval study use only the standard library. This command prints the excerpt IDs, full selected context and UTF-8 byte count. It works without a model.

~~~sh
python -m docket examples/inventory "How many boxes arrived at North Dock?" --history examples/history.jsonl --preview
~~~

For generation use a trusted local llama.cpp server. The example configuration uses [b13559](https://github.com/ggml-org/llama.cpp/releases/tag/b13559) with [Qwen3.5-9B Q4_K_M](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/blob/main/Qwen3.5-9B-Q4_K_M.gguf). Review the model's terms before downloading it. Adjust offload for your hardware.

~~~sh
llama-server -m Qwen3.5-9B-Q4_K_M.gguf -a qwen35-9b-q4 --host 127.0.0.1 --port 18761 -np 1 -c 32768 -ngl 99 --jinja --reasoning off --no-webui -b 512 -ub 256 -fa on -ctk q8_0 -ctv q8_0
~~~

In a second terminal, use an output directory that does not yet exist.

~~~sh
python -m docket examples/inventory "Write handoff.md for CX-48. Reconcile the initial and amended orders, arrivals, damage and replacement status at North Dock. Cite file names." --history examples/history.jsonl --out handoff
~~~

Check the generated text against [the initial order](examples/inventory/order.md), [amendment](examples/inventory/change.md) and [receipts](examples/inventory/receipt.csv). Expected facts include 34 received, one damaged, no completed inspection. No model guarantee is implied. Omitting --out returns proposed documents inside the JSON response. The standalone CLI always works on a temporary copy.

## What runs

1. **Snapshot.** Re-read visible text documents and allowed sessions every turn. Exclude linked files, hidden entries and unsupported formats. Origins stay attached to the selected excerpts.
2. **Select.** Rank line ranges using BM25-style term weights, whole identifiers and CJK bigrams. Reserve room for user preferences, records matching distinct IDs and separate sources. Spend the remaining bytes on marginal term coverage and additional context. Preserve the order within each source.
3. **Generate.** Call a loopback HTTP endpoint. Credentials and proxy settings are not read. Use a shorter context if the server rejects the length. Every returned usage record, including a repair attempt, goes to the meter.
4. **Verify effects.** Check each requested path and body before replacing files. Re-read destinations, reject stale or partial originals and attempt rollback if a batch fails. Validate JSON and the shape of tabular outputs. An invalid draft can get one format repair. The model has no shell or code execution tool.

See [agent](docket/agent.py), [selection](docket/evidence.py), [storage](docket/files.py) and the [ClawArena bridge](bridge/README.md). The latter uses the native history/session handlers and the official CLI to evaluate a custom framework. The setup guide specifies the extra framework mapping and the boundary between model-visible data and the evaluator.

## What the small study measures

The [shipping desk experiment](evaluation/README.md) tests 240 generated bilingual workspaces at two budgets. All methods see the same source material. A case counts only when **all** required sentences appear verbatim in the selected context.

| UTF-8 bytes | First blocks | BM25 | BM25 + recent user turns | DocketLab |
|---:|---:|---:|---:|---:|
| 8,192 | 16 | 204 | **228** | 223 |
| 42,300 | 105 | 212 | **240** | **240** |

These are development data. The first run exposed missing earlier preferences and scattered IDs, which informed the revision. Under the smaller budget, DocketLab still misses nine near-duplicate cases and eight time-cutoff cases. The [failure breakdown](evaluation/results.md) includes both the stronger baseline and the tradeoffs. This experiment measures retrieval coverage only. Answer quality and side effects require separate tests.

~~~sh
python -m unittest discover -s tests -p 'test_solver.py'
python -m unittest discover -s tests -p 'test_standalone.py'
python -m unittest discover -s tests -p 'test_boundaries.py'
python -m unittest evaluation.test_study
python -m evaluation.study
~~~

## Operating limits

- Supply a small, disposable directory of approved records. The scanner admits at most 100 supported files, 4 MiB each and 12 MiB in total. History is an optional local JSONL file of at most 1 MiB. Read [the example](examples/history.jsonl) for the four fields.
- Quote paths with spaces. Use explicit instructions such as "Write brief.md" or "Update memo.txt". The path parser is a conservative heuristic. It may miss a valid request or misread an ambiguous sentence. Review every result. Output formats are Markdown, text, reStructuredText, JSON, JSONL, CSV and TSV, up to eight files and 128 KiB per file.
- In file-scoped requests, a large unreferenced table dominated by one repeated row pattern can stay in the file inventory without consuming the context. Matching terms, explicit file names and broad read requests override this heuristic. It can miss a link expressed only through a synonym.
- Only run against a trusted local endpoint. Review the context using --preview before sharing any result. Model answers can contain source data, false statements or misleading claims about actions. Check the saved file list and file contents. Inspect spreadsheet text before opening it in software that interprets formulas.
- The filesystem checks assume a private workspace without concurrent writers. Individual replacements are atomic on supported filesystems. A batch cannot guarantee recovery from a crash. Run external benchmark scripts in a separate OS sandbox.

Original code and generated fixtures are MIT licensed. Third-party models, software and benchmark data keep their own terms. OpenAI Codex assisted with implementation, experiments and documentation.
