# What evidence fits?

An operator needs the receiving bays from four receipts in one long ledger. A context builder that selects one excerpt per file can retrieve an impressive variety of sources while dropping a required receipt. This experiment checks whether all designated source sentences reach the context together.

The data are original, synthetic shipping records. The experiment runs fully offline with Python 3.12 and the standard library. There is no language model, external dataset, answer grader or leaderboard submission.

## Development results

Failures in the first run guided two changes to the packer. These are development measurements on the same frozen inputs. The strongest lexical baseline covered more cases than the revised packer under the smaller budget.

| Method | 8,192 bytes, all | Sentences | 42,300 bytes, all | Sentences |
|---|---:|---:|---:|---:|
| Prefix | 16/240 | 60/480 | 105/240 | 291/480 |
| Prefix and suffix | 6/240 | 77/480 | 121/240 | 306/480 |
| BM25 | 204/240 | 419/480 | 212/240 | 439/480 |
| BM25 with recent user turns | **228/240** | **466/480** | **240/240** | **480/480** |
| Initial Docket | 211/240 | 446/480 | 229/240 | 469/480 |
| Revised Docket | 223/240 | 459/480 | **240/240** | **480/480** |

The first packer used a recent-turn window and extracted older preferences with keywords. Eleven early conventions fell outside both filters even at 42,300 bytes. The revision keeps a complete dialogue when it fits in memory and reserves space for distinct requested identifiers before diversifying across sources. Both changes were measured together.

At 8,192 bytes, the revised packer recovered 11 preference cases and six same-ledger lookups. It also lost one previously complete scan history and four near-duplicate cases, a net gain of 12 cases, or 5 percentage points. All 17 remaining failures came from two scenarios. Eight lacked one or both scans at the cutoff. Nine lacked the signed live unload amid similar requests. A higher aggregate can hide a regression on the same inputs. Try `cutoff-en-03` and `copies-zh-02` to inspect two regressions, then `ledger-en-06` to see a recovery.

The [initial run record](initial-misses.json) contains the earlier source digest and every missing label by budget. Cases absent from a budget's list had all designated sentences. The earlier implementation was a development version. The command below reruns the current implementation and all four baselines. The archived label lists let a reader recount the initial run without embedding a second copy of the packer.

## Reproduce from the repository root

~~~sh
python -B -m unittest evaluation.test_study -v
python -B -m evaluation.study
python -B -m evaluation.study --case ledger-en-06
python -B -m evaluation.study --json > retrieval.json
~~~

The default command prints the [full results table](results.md) as Markdown. A single case prints its question, designated sentences and missing labels for every method. The JSON export contains 480 rows, one per case and budget, plus the input manifest and the LF-normalized SHA-256 of the evidence module. Keep the module revision with the report. The output depends on the implementation in your checkout.

## Workloads

[The generator](corpus.py) builds 10 scenarios with 12 randomized layouts each and paired English and Chinese versions. The 240 cases are variations on 10 templates. The paired translations share identifiers, amounts and line positions. Each case has nine files, four mail or chat histories and 14 prior dialogue turns. Their combined text ranges from 62,578 to 71,648 UTF-8 bytes. Every workspace exceeds both budgets.

| Scenario | What the context needs | Sentences per case |
|---|---|---:|
| receipt | One receiving record keyed by a shipment ID | 1 |
| revision | A signed quantity and the approved amendment despite a competing proposal | 2 |
| cutoff | The two latest scans by the specified time among 20 entries in mixed order | 2 |
| join | An assignment and an acceptance linked by a seal ID absent from the question | 2 |
| copies | Two signed events among 23 nearly identical unsigned requests | 2 |
| ledger | Four different receipts in one source | 4 |
| followup | The prior user turn identifying the shipment and its receipt | 2 |
| preference | The user's first-turn convention and a later quantity | 2 |
| handoff | The customer's request from mail and actual unloading from chat | 2 |
| bilingual | A receiving record in the other language amid mixed-language logs | 1 |

Before any ranking run, the seed, budgets, corpus digest and separate digest of all 480 designated sentences were fixed in [manifest.json](manifest.json). Each sentence occurs exactly once in its workspace. To inspect the digests, run `python -B -m evaluation.corpus`. The runner checks the manifest before scoring. Digests cover canonical UTF-8 JSON lines in generation order, with sorted object keys, compact separators and a trailing LF on each line.

## Comparisons

Every method receives the same current question, documents, history and prior turns. The cap applies to the returned context only, including provenance headers and any instructions or conversation the builder includes. Both 8,192 and 42,300 are byte limits. The latter is the normal packer budget. Byte counts differ from token counts and the Chinese and English texts have different lengths.

The four baselines use Docket's tokenizer, block boundaries and source headers. They see the main dialogue as a final searchable transcript after the files in name order and historical sessions in timestamp order. They can spend their entire budget on rendered passages. Docket allocates space to its own file list, memory and framing. This compares complete context builders, so the differences include memory policy and overhead.

| Method | How it spends the budget |
|---|---|
| head | Take the UTF-8 prefix of the rendered stream. |
| bookends | Divide space between the start and end, with one newline between them. Ignore incomplete UTF-8 characters at a cut. |
| bm25 | Rank bodies by Okapi BM25 using distinct terms in the current question. |
| bm25_recent | Add the last two user questions to the lexical query. Those terms can also retrieve the dialogue itself. |
| docket | Call the production `packet(task, docs, budget)` and inspect its returned text. |

Both lexical rankers use $k_1 = 1.2$, $b = 0.75$ and $\log(1 + (N - df + 0.5)/(df + 0.5))$ with document frequencies over blocks. Ties keep source order. The greedy pass keeps a whole rendered block when it fits and continues to smaller candidates when it does not. No retriever receives the labels.

## Reading a score

- **All present** counts cases with every designated sentence in the returned text. A partial case earns zero here.
- **Sentences** counts individual hits out of 480 at each budget. An exact substring earns one hit even if it appears many times.
- **Docket only** and **Other only** count paired cases where just one method had every sentence. A tie includes two incomplete contexts even if their sentence counts differ.
- **Mean bytes** includes all returned text. The evaluation fails if any method exceeds the cap.

A hit says only that the specified text survived retrieval. A model could still choose the wrong time, trust an unsigned draft or add two unrelated totals. The metric gives no credit for a paraphrase and does not penalize irrelevant passages beyond their byte cost. The same layouts are tested at two budgets. Translations and templates are correlated. Treat the results as development diagnostics and keep the failures visible.
