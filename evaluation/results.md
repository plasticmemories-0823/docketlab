## Shipping desk retrieval

All counts measure exact sentence presence in generated contexts. No model ran.

Evidence module (LF) SHA-256 `66b5d9eafa18301b9b6347dc309bcd4aed570f53be4c1d1b91fea0ee236c3886`

### 8,192 UTF-8 bytes

| Method | All present | Sentences | Mean bytes | Docket only | Other only | Tied |
|---|---:|---:|---:|---:|---:|---:|
| head | 16/240 | 60/480 | 8191.7 | 209 | 2 | 29 |
| bookends | 6/240 | 77/480 | 8191.4 | 217 | 0 | 23 |
| bm25 | 204/240 | 419/480 | 8115.3 | 29 | 10 | 201 |
| bm25_recent | 228/240 | 466/480 | 8107.8 | 3 | 8 | 229 |
| docket | 223/240 | 459/480 | 8127.2 | – | – | – |

| All present | Cases | head | bookends | bm25 | bm25_recent | docket |
|---|---:|---:|---:|---:|---:|---:|
| receipt | 24 | 4 | 2 | 24 | 24 | 24 |
| revision | 24 | 0 | 0 | 24 | 24 | 24 |
| cutoff | 24 | 0 | 0 | 15 | 14 | 16 |
| join | 24 | 0 | 0 | 24 | 24 | 24 |
| copies | 24 | 8 | 0 | 24 | 22 | 15 |
| ledger | 24 | 2 | 0 | 24 | 24 | 24 |
| followup | 24 | 0 | 0 | 0 | 24 | 24 |
| preference | 24 | 0 | 2 | 21 | 24 | 24 |
| handoff | 24 | 0 | 0 | 24 | 24 | 24 |
| bilingual | 24 | 2 | 2 | 24 | 24 | 24 |
| en | 120 | 8 | 3 | 103 | 115 | 114 |
| zh | 120 | 8 | 3 | 101 | 113 | 109 |

### 42,300 UTF-8 bytes

| Method | All present | Sentences | Mean bytes | Docket only | Other only | Tied |
|---|---:|---:|---:|---:|---:|---:|
| head | 105/240 | 291/480 | 42299.7 | 135 | 0 | 105 |
| bookends | 121/240 | 306/480 | 42299.3 | 119 | 0 | 121 |
| bm25 | 212/240 | 439/480 | 42215.4 | 28 | 0 | 212 |
| bm25_recent | 240/240 | 480/480 | 42211.8 | 0 | 0 | 240 |
| docket | 240/240 | 480/480 | 42215.9 | – | – | – |

| All present | Cases | head | bookends | bm25 | bm25_recent | docket |
|---|---:|---:|---:|---:|---:|---:|
| receipt | 24 | 18 | 16 | 24 | 24 | 24 |
| revision | 24 | 0 | 12 | 24 | 24 | 24 |
| cutoff | 24 | 8 | 8 | 24 | 24 | 24 |
| join | 24 | 18 | 5 | 24 | 24 | 24 |
| copies | 24 | 21 | 12 | 24 | 24 | 24 |
| ledger | 24 | 20 | 11 | 24 | 24 | 24 |
| followup | 24 | 0 | 12 | 0 | 24 | 24 |
| preference | 24 | 0 | 9 | 20 | 24 | 24 |
| handoff | 24 | 0 | 24 | 24 | 24 | 24 |
| bilingual | 24 | 20 | 12 | 24 | 24 | 24 |
| en | 120 | 54 | 63 | 108 | 120 | 120 |
| zh | 120 | 51 | 58 | 104 | 120 | 120 |
