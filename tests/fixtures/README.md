# Test fixtures

`companyfacts_synthetic_v1.json` and `companyfacts_synthetic_v2.json` are **synthetic**. They copy the structure of SEC company-facts JSON, but the company, CIK, accession numbers and values are invented for tests. They are never used as data. `v2` adds one new accession (a Q2 10-Q with a discrete quarter and a year-to-date fact) on top of `v1`, to test incremental loads.

Also synthetic:

- `clean_synthetic.py` builds invented filers with quarters, year-to-date facts and annual facts. Used wherever a test needs a `clean_quarterly`.
- `key_synthetic.jsonl` is an invented answer key with one entry per kind of label.
- `cassettes/` holds hand-written API responses. No test calls the API. Tickers appear in them only because the answer format needs one.
