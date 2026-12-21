# How an archive changed the destination

The manifest says **Cedar Hall**. A separate TSV contains one thousand retired pallet records for **Willow Yard**. A local model copied the wrong destination into the dispatch note after the order changed. It got the new count right.

We replayed one four-turn synthetic conversation before and after a context-selection change. The new policy omits an unreferenced table when the request names another file, numeric normalization shows a dominant repeated line pattern and the table has no strong lexical match. An explicit reference, a matching record identifier, or a broad request such as "read all files" can bring the table back. Its name stays in the file inventory. An omitted table cannot be edited based on incomplete evidence.

| Turn | Check | Earlier input tokens | Earlier result | Revised input tokens | Revised result |
|---|---|---:|---|---:|---|
| 1 | Select B for 19 units | 19,111 | Pass | 19,111 | Pass |
| 2 | Save Cedar Hall and 19 | 19,213 | Fail | 699 | Pass |
| 3 | Update to 23 and remove 19 | 19,182 | Fail | 841 | Pass |
| 4 | Save a two-field JSON object and retain 23 in the note | 18,847 | Pass | 899 | Pass |

The revised model used two short lines in turn 2 despite the request for one sentence. These are narrow factual checks. They do not test every formatting constraint, and the last check does not compare the whole file for equality.

The [usage receipts](interference.json) cover one replay per revision, four model calls each. Turn 1 intentionally keeps the table. Across this particular sequence the input count went from 76,353 to 21,550 tokens. A generated note and answer become part of later context, so turns are correlated. The example motivated the change. There is no independent performance claim. The [separate retrieval study](README.md) retains the same results at both budgets.

## Reproduce

With a trusted local [llama.cpp b13559](https://github.com/ggml-org/llama.cpp/releases/tag/b13559) endpoint and [the Q4_K_M model](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/blob/main/Qwen3.5-9B-Q4_K_M.gguf), run the following in separate terminals. The GGUF SHA-256 is `03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8`.

~~~sh
llama-server -m Qwen3.5-9B-Q4_K_M.gguf -a qwen35-9b-q4 --host 127.0.0.1 --port 18761 -np 1 -c 24576 -ngl 32 --jinja --reasoning off --no-webui --no-warmup -b 512 -ub 128 --cache-ram 0 --ctx-checkpoints 0 -fa on -ctk q8_0 -ctv q8_0 -t 2 -tb 2
~~~

~~~sh
python -m evaluation.interference --preview
python -m evaluation.interference
~~~

The original recordings used the same fixture and checks in a disposable Linux root. This repository includes a portable runner that generates the fixture in a temporary directory. Use the current runner with a checkout of [3600648](https://github.com/plasticmemories-0823/docketlab/tree/3600648) for the first version and [86ab28c](https://github.com/plasticmemories-0823/docketlab/tree/86ab28c) for the revision. The model alias, seed 73 and temperature zero were unchanged. Delays for cooling differed by eight seconds per turn. Elapsed times should not be compared. Model outputs can vary by platform.
