# SPEC-01b: Data download, loading, splits, text, data card (detailed, normative)

This file replaces the short **SPEC-01.1–01.6** in `01-data.md`. It is written for someone who has never
seen this codebase. Section IDs from `01-data.md` (`SPEC-01.x`) stay valid and are given next to each heading.
If anything here is ambiguous, the code is wrong until this file is fixed: ask, then update this file in
the same PR.

**Prerequisite:** SPEC-00c is done (`config.py`, `paths.py`, `logs.py`). This spec uses `get_settings()`,
`raw_dir()`, `processed_dir()`, `ensure_dir()`, `get_logger()` and `configure_logging()`.

---

## 0. Files covered, and the order to write them

Easiest and purest first. Everything up to step 6 is testable without the network or the real dataset.

| # | File | Who writes it | Section |
|---|---|---|---|
| 1 | `src/esci_search/data/__init__.py` | **you** (empty except a docstring) | — |
| 2 | `src/esci_search/data/text.py` + `tests/unit/test_text.py` | **you** | §3, §10.1 |
| 3 | `src/esci_search/data/splits.py` + `tests/unit/test_splits.py` | **you** | §4, §10.2 |
| 4 | `src/esci_search/data/load.py` + `tests/unit/test_load_validation.py` | **you** | §5, §10.3 |
| 5 | `configs/data_checksums.json` | copy from §9.1 | §6.2 |
| 6 | `src/esci_search/data/download.py` + `tests/unit/test_download.py` | **you** | §6, §10.4 |
| 7 | `src/esci_search/data/build.py` + `tests/unit/test_build_processed.py` | **you** | §7, §10.5 |
| 8 | `src/esci_search/data/datacard.py` + `tests/unit/test_datacard.py` | **you** | §8.1, §10.6 |
| 9 | `src/esci_search/data/__main__.py` | **you** | §8.2 |
| 10 | `tests/data/test_counts.py` (marker `data`) | **you** | §10.7 |
| 11 | `Makefile` (`data` target) | edit per §9.2 | §9.2 |
| 12 | run `make data`, then `python -m esci_search.data fixture` | **you** | §8.3 |

Same loop as before: a few tests → see them fail → code → `uv run pytest <file> -q` and `uv run mypy` → repeat.

Nothing new to install. Downloads use the standard library (`urllib.request`), not `requests`.

---

## 1. Facts checked against the real files (2026-12-05)

These were measured on the pinned commit, with pandas 3.1.1 and pyarrow 26.0.1, before this spec was written.
Where this spec makes a rule, the rule is based on this table rather than on a guess.

| Fact | Value | Consequence in this spec |
|---|---|---|
| Pinned commit of `amazon-science/esci-data` | `7916cdf6ab75a462e77f20ab40428a10923998d5` (`main` on 2026-12-05) | `ESCI_COMMIT` (§6.1) |
| The two parquet files are Git LFS objects | `raw.githubusercontent.com` returns a 130-byte pointer; `github.com/.../raw/<sha>/...` redirects (302) to `media.githubusercontent.com` with the real bytes | the URL form in §6.1, the LFS guard in §6.3 |
| The sha256 of each file is known **before** downloading | the LFS pointer contains `oid sha256:...`; it equals `sha256sum` of the downloaded file | checksums are pinned in §9.1, **no trust-on-first-use** |
| File sizes | examples 51,286,808 B; products 1,108,857,465 B (1.1 GB); sources 1,682,802 B | §6.3 progress logging |
| `products.parquet` has **one row group** | 1,814,924 rows in one group | a `filters=` read cannot skip data: peak RAM is about **3.8 GB** with or without the filter (§5.2) |
| String columns load as pandas `str` dtype (pandas 3) | not `object` | tests check `pd.api.types.is_string_dtype`, not a dtype name |
| US small version | 29,844 queries / 601,354 judgments; train 20,888 / 419,653; test 8,956 / 181,701 | equals the official README; asserted in §10.7 |
| US products | 1,215,854 rows, `product_id` unique, always 10 characters | §5.3 rule P2 |
| Nulls in US products | title 0; bullets 178,776; brand 72,335; color 406,104. No empty strings, none whitespace-only | `None` handling in §3, §7.2 |
| Every US small `product_id` exists in US products | 0 missing | rule X5 is a guard, not a filter |
| `query_id` | unique per query string, in exactly one locale, in exactly one split | rules X3, X4 |
| Queries with leading/trailing/double spaces | 818 in US small | raw `query` is stored as is; `normalize_query` is for cache keys (§3.3) |
| Judged products per query (US small) | min 8, median 16, p95 40, max 188 | data card |
| Queries with IDCG = 0 (all `I`) | 0 | still computed and reported (EVAL_PROTOCOL §3) |
| Discriminative queries (≥ 2 distinct gains) | 29,843 of 29,844 | data card |
| HTML in US bullets | 4,101 bullets; mostly `<b> <p> <br> <li> <strong> <ul> <br/>` | §3.1 tag regex |
| `<` used as "less than" in bullets | e.g. `<220LBS ,flat road and full power)...` | the naive regex `<[^>]+>` would **delete product text** up to the next `>`; §3.1 uses a tag-shaped regex |
| Bullets containing `\n` | 997,841 (bullet points are newline-separated) | `\n` → space |
| Titles changed by NFKC | 15,741 | NFKC is applied (full-width chars, ligatures) |
| Dev split with seed 42 (§4) | 1,500 queries / 30,037 judgments; first five ids `[1018, 28740, 28419, 36262, 76443]` | regression values in §10.7 |
| Test queries whose normalized text also occurs in train | 0 of 8,956 | data card (leakage signal) |

The test-split numbers above are **counts only**. No system was scored on the test split.

---

## 2. Concepts to read first

### 2.1 Parquet and pyarrow in 60 seconds

Parquet is a **columnar** file format: each column is stored separately and compressed. Two consequences:

- `pd.read_parquet(path, columns=[...])` reads **only** those columns. Leaving out `product_description`
  (the largest text column) is the single biggest memory saving we have.
- `filters=[("product_locale", "==", "us")]` can skip whole **row groups** whose statistics rule them out.
  Our products file has only one row group, so the filter is applied **after** reading. Use it anyway: it keeps
  the code correct if Amazon ever re-writes the file with more groups.

A parquet file begins and ends with the 4 magic bytes `PAR1`. That is how §6.3 tells real data from an LFS pointer.

### 2.2 Streaming a download, hashing it, and renaming atomically

A 1.1 GB file should never be held in memory. Read the HTTP response in chunks, and for each chunk:
write it to `name.part` **and** feed it to `hashlib.sha256()`. When the stream ends, compare the hash with the
expected one. Only if it matches, `os.replace(part, final)`.

`os.replace` is **atomic** on the same filesystem: other code sees either the old state (no file) or the
complete file, never a half-written one. So "the file exists" can safely mean "the file is complete".
If the download dies halfway, only `name.part` is left behind (it is git-ignored) and the next run starts over.

### 2.3 Seeded randomness with numpy

```python
rng = np.random.default_rng(42)
rng.permutation(5)      # same output on every machine, every run, for seed 42
```

Never use `np.random.seed(...)` or `random.shuffle(...)`: they change **global** state, so any other code
that draws random numbers would change our split.

### 2.4 Reading list

| Feature | Official docs | Used in |
|---|---|---|
| `pd.read_parquet(columns=, filters=)`, `DataFrame.to_parquet(index=False)` | <https://pandas.pydata.org/docs/reference/api/pandas.read_parquet.html> | §5, §7 |
| pandas categoricals (`pd.CategoricalDtype`) | <https://pandas.pydata.org/docs/user_guide/categorical.html> | §5.1 |
| `pd.api.types.is_string_dtype` | <https://pandas.pydata.org/docs/reference/api/pandas.api.types.is_string_dtype.html> | §10 |
| `urllib.request.urlopen` | <https://docs.python.org/3/library/urllib.request.html> | §6 |
| `hashlib.sha256` | <https://docs.python.org/3/library/hashlib.html> | §6 |
| `os.replace` | <https://docs.python.org/3/library/os.html#os.replace> | §6 |
| `np.random.default_rng`, `Generator.permutation` | <https://numpy.org/doc/stable/reference/random/generator.html> | §4 |
| `re` (`re.sub`, `\s+`) | <https://docs.python.org/3/library/re.html> | §3 |
| `html.unescape` | <https://docs.python.org/3/library/html.html> | §3 |
| `unicodedata.normalize("NFKC", s)` | <https://docs.python.org/3/library/unicodedata.html> | §3 |
| `argparse` subcommands | <https://docs.python.org/3/library/argparse.html#sub-commands> | §8.2 |
| pytest `monkeypatch.setattr`, `tmp_path` | <https://docs.pytest.org/en/stable/how-to/monkeypatch.html> | §10 |

---

## 3. `data/text.py` (SPEC-01.4): cleaning product text and queries

Pure functions: no files, no pandas. That is why it is first.

```python
DEFAULT_FIELDS: Final = ("title", "brand", "color", "bullets")
BULLETS_MAX_CHARS: Final = 1000
FIELD_SEP: Final = " | "

def clean_field(x: str | None, *, max_chars: int | None = None) -> str
def build_doc_text(p: Mapping[str, str | None], fields: Sequence[str] = DEFAULT_FIELDS) -> str
def normalize_query(q: str) -> str
```

### 3.1 `clean_field`

Steps, **in this order** (the order matters, see the notes):

1. `None` → return `""`.
2. Replace HTML tags with a space using this regex (compile it once at module level):
   `_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?>")`
3. `html.unescape(...)` (`&amp;` → `&`, `&quot;` → `"`).
4. `unicodedata.normalize("NFKC", ...)`.
5. Replace every run of whitespace (`\s+`, which includes `\r`, `\n`, `\t`) with one space, then `.strip()`.
6. If `max_chars` is given and the text is longer: cut to `max_chars`, then cut back to the last space
   **inside** that prefix (`text[:max_chars].rsplit(" ", 1)[0]`). If the prefix has no space, keep the
   hard cut. `max_chars <= 0` → `ValueError`.

Notes:
- **Why a tag-shaped regex.** The short spec used `<[^>]+>`. On real bullets such as
  `Max Load <220LBS ,flat road and full power). SHIMANO 9-speed shifter >` it deletes everything between the
  `<` and the next `>`, i.e. real product text. A tag must start with a letter (`<b>`, `</p>`, `<br/>`,
  `<li class="x">`); `<220` does not. See AI_USAGE entry #5.
- **Why strip tags before unescaping.** `&lt;b&gt;` is the literal text `<b>` that the seller typed. If we
  unescaped first, it would become a tag and be stripped.
- **Why NFKC.** Full-width `ｉＰｈｏｎｅ` → `iPhone`, `ﬁ` → `fi`. Queries get the same treatment (§3.3), so
  both sides match.

| Input | Output |
|---|---|
| `None` | `""` |
| `"  Hello\n\tworld  "` | `"Hello world"` |
| `"<b>Strong</b> grip<br/>Easy"` | `"Strong grip Easy"` |
| `"Max Load <220LBS, flat road>"` | `"Max Load <220LBS, flat road>"` (unchanged) |
| `"Tom &amp; Jerry"` | `"Tom & Jerry"` |
| `"&lt;b&gt;bold&lt;/b&gt;"` | `"<b>bold</b>"` |
| `"ｉＰｈｏｎｅ"` | `"iPhone"` |
| `"aaa bbb ccc"`, `max_chars=6` | `"aaa"` |
| `"abcdefgh"`, `max_chars=4` | `"abcd"` |

### 3.2 `build_doc_text`

- `p` has the keys `title`, `brand`, `color`, `bullets` (the column names `load_products` returns, §5.2) with the
  **raw, uncleaned** values (`str | None`). A pandas row from `itertuples()`/`to_dict("records")` works.
- For each name in `fields`, in that order: `clean_field(p[name], max_chars=BULLETS_MAX_CHARS if name == "bullets" else None)`.
- Join the **non-empty** results with `FIELD_SEP`. All empty → `""`.
- An unknown field name → `KeyError` (do not silently skip it; it is a programming error).
- `product_description` is **not** a field in v1 (DESIGN §3).

| `p` | Result |
|---|---|
| title `"Case"`, brand `"Apple"`, color `None`, bullets `"<li>Clear</li>"` | `"Case \| Apple \| Clear"` |
| all `None` | `""` |

### 3.3 `normalize_query`

`NFKC` → `.lower()` → collapse whitespace → strip. No HTML handling (queries have none).
`normalize_query("  ＩPhone   13 ")` → `"iphone 13"`. Used for cache keys (SPEC-05), logs, and the data card's
leakage check. Retrievers do **their own** tokenization (SPEC-02.1); do not call this from a retriever.

---

## 4. `data/splits.py` (SPEC-01.3): train / dev / ci_dev / test

```python
DEV_SIZE: Final = 1500
CI_DEV_SIZE: Final = 200
NO_ORDER: Final = -1
SPLIT_ORDER: Final = ("train", "dev", "ci_dev", "test")

def make_splits(examples: pd.DataFrame, *, seed: int) -> pd.DataFrame:
    """Return DataFrame[query_id:int64, split:str, order:int32]; one row per (query, split) membership."""
```

Input: the US small examples from §5.1 (it needs only the columns `query_id` and `split`).

Algorithm (**frozen after W1**: changing it changes every dev number):
1. `train_ids = sorted(set of query_id where split == "train")`, as Python ints ascending.
2. `perm = np.random.default_rng(seed).permutation(len(train_ids))`.
3. `dev = [train_ids[i] for i in perm[:DEV_SIZE]]`. A query's `order` is its position in `dev` (0-based).
4. `ci_dev = dev[:CI_DEV_SIZE]`, with the **same** `order` values (0…199). These queries are listed **twice**:
   once with split `dev`, once with split `ci_dev`.
5. Remaining train ids → `train`; all official test ids → `test`. Both get `order = NO_ORDER` (-1).
6. Sort the output by (`SPLIT_ORDER` position, `order`, `query_id`) and reset the index.
   The output is then byte-for-byte the same on every run.

Errors: fewer than `DEV_SIZE` train queries → `DataError` (it happens with tiny test frames, so say how many there were).

Why `order` exists: SPEC-04.1 loads dev queries in sampled order, so `--limit 100` always means the same 100 queries.
Why `-1` and not a null: an `int32` column cannot hold `NaN`; a nullable `Int32` would work but makes every
consumer handle `pd.NA`. `-1` is never a valid position.

Row counts on the real data: train 19,388 + dev 1,500 + ci_dev 200 + test 8,956 = **30,044** rows.

---

## 5. `data/load.py` (SPEC-01.2): load and validate

```python
LABELS: Final = ("E", "S", "C", "I")

def load_examples(raw: Path, *, locale: str = "us", small_version: bool = True) -> pd.DataFrame
def load_products(raw: Path, *, locale: str = "us") -> pd.DataFrame
def validate_examples(examples: pd.DataFrame, product_ids: pd.Series) -> None
def validate_products(products: pd.DataFrame) -> None
```

Loading and validating are separate functions so the tests can feed hand-made bad frames to the validators.

### 5.1 `load_examples`

- Read `raw / "shopping_queries_dataset_examples.parquet"` with
  `columns=["example_id", "query", "query_id", "product_id", "product_locale", "esci_label", "small_version", "split"]`.
- Keep rows with `product_locale == locale` and, if `small_version`, `small_version == 1`. Then drop `small_version`.
- Convert `esci_label` to `pd.CategoricalDtype(LABELS)` and `split` to `pd.CategoricalDtype(["train", "test"])`.
  **Before** converting, check that every value is allowed; `astype(category)` turns unknown values into `NaN` silently,
  so the check has to come first (that is rule X1).
- Missing file → `DataError(f"missing {path}; run `make data` first")`.
- Return with a fresh `RangeIndex` (`reset_index(drop=True)`).

### 5.2 `load_products`

- Read `raw / "shopping_queries_dataset_products.parquet"` with
  `columns=["product_id", "product_title", "product_brand", "product_color", "product_bullet_point", "product_locale"]`
  and `filters=[("product_locale", "==", locale)]`.
- Rename to the short names: `product_title → title`, `product_brand → brand`, `product_color → color`,
  `product_bullet_point → bullets`. Drop `product_locale`.
- Memory: about **3.8 GB peak** for this call (§1). Load it once per process, and never at import time.
  This is fine on the dev machine (15 GB under WSL). If it ever is not, the fix is reading with
  `pyarrow.parquet.ParquetFile.iter_batches`; do not do that now.

### 5.3 Validation rules

Each rule that fails raises `DataError` with: the rule id, the **number** of bad rows, and up to **5 example rows**
(`bad.head(5).to_string()`). Check the rules in the order listed and raise on the first failure.

`validate_examples(examples, product_ids)`:

| Rule | Bad when |
|---|---|
| X1 | `esci_label` not in `LABELS`, or `split` not in {train, test} (check on the raw strings) |
| X2 | null in `query_id`, `product_id`, or `query` |
| X3 | a duplicated (`query_id`, `product_id`) pair |
| X4 | a `query_id` with more than one distinct `query` string |
| X5 | a `product_id` not in `product_ids` (the ids of the products table for the **same locale**) |
| X6 | a `query_id` that appears in both `train` and `test` |

`validate_products(products)`:

| Rule | Bad when |
|---|---|
| P1 | null `product_id` |
| P2 | duplicated `product_id` |

Nulls in `title`, `brand`, `color`, `bullets` are **allowed** (they are normal, see §1).

---

## 6. `data/download.py` (SPEC-01.1): pinned, verified download

### 6.1 Constants

```python
ESCI_REPO: Final = "amazon-science/esci-data"
ESCI_COMMIT: Final = "7916cdf6ab75a462e77f20ab40428a10923998d5"
FILES: Final = (
    "shopping_queries_dataset_examples.parquet",
    "shopping_queries_dataset_products.parquet",
    "shopping_queries_dataset_sources.csv",
)
CHUNK: Final = 1 << 20          # 1 MiB

def file_url(name: str) -> str:
    return f"https://github.com/{ESCI_REPO}/raw/{ESCI_COMMIT}/shopping_queries_dataset/{name}"
```

Use the `github.com/<repo>/raw/<sha>/...` form, **not** `raw.githubusercontent.com`: only the first one
follows LFS to the real bytes (§1). `urlopen` follows the 302 redirect by itself.

### 6.2 Checksums

```python
def load_checksums(path: Path = Path("configs/data_checksums.json")) -> dict[str, str]
```

- The file is committed (§9.1) and maps each name in `FILES` to its lowercase hex sha256.
- Missing file, invalid JSON, or a name in `FILES` without an entry → `DataError`.
- There is **no** trust-on-first-use: the expected hashes are known in advance from the LFS pointers.
  A new ESCI commit means updating `ESCI_COMMIT` **and** this file in the same PR.

### 6.3 `download_all`

```python
def download_all(dest: Path, *, checksums: Mapping[str, str], force: bool = False) -> dict[str, str]:
    """Make sure every file in FILES is in dest and verified; return {name: sha256}."""

def sha256_file(path: Path) -> str            # reads in CHUNK-sized pieces
def _open_url(url: str) -> BinaryIO            # urllib.request.urlopen(url, timeout=60); tests monkeypatch this
```

For each name in `FILES`:
1. `final = dest / name`. If `final` exists and not `force`: compute `sha256_file(final)`.
   Equal to the expected hash → log `"ok (cached)"` and continue. Different → `DataError` that says the file is
   corrupt and to rerun with `--force`. **Never** silently overwrite a file the user has.
2. Otherwise stream `_open_url(file_url(name))` into `dest / f"{name}.part"` in `CHUNK` pieces, updating a
   `hashlib.sha256()` as you go. Log progress at INFO every 100 MiB (the products file takes a few minutes).
3. **LFS guard:** if the first bytes start with `b"version https://git-lfs"` → `DataError("got a Git LFS pointer, not data: ...")`.
   For `.parquet` names, the file must also start **and** end with `b"PAR1"`; otherwise `DataError`.
4. Hash differs from the expected one → delete the `.part` file, `DataError` naming the file, the expected hash and
   the actual hash.
5. `os.replace(part, final)`.

`ensure_dir(dest)` first. Any `OSError`/`URLError` from the network becomes `DataError(...)` with `from e`.

---

## 7. `data/build.py` (SPEC-01.6): raw → processed

This is the pipeline without the network, so it can be tested on tiny hand-made parquet files.

```python
FORMAT_VERSION: Final = 1

def build_processed(raw: Path, out: Path, *, seed: int, input_sha256: Mapping[str, str]) -> dict[str, Any]:
    """Write queries/qrels/products parquet + manifest.json into out; return the manifest dict."""

def is_up_to_date(out: Path, *, seed: int, input_sha256: Mapping[str, str]) -> bool
```

### 7.1 Steps

1. `examples = load_examples(raw)`, `products = load_products(raw)`.
2. `validate_products(products)`, then `validate_examples(examples, products["product_id"])`.
3. `splits = make_splits(examples, seed=seed)`.
4. Build and write the three tables below with `to_parquet(path, index=False)`. Write each to `name.part` and
   `os.replace` it, as in §6, so a crash never leaves a half-written table that looks complete.
5. Write `manifest.json` **last** (it is the "everything is done" marker): `json.dumps(..., indent=2, sort_keys=True)`.

### 7.2 Outputs in `data/processed/`

| File | Columns (dtype) | Rows (real data) | Sort order |
|---|---|---|---|
| `queries.parquet` | `query_id` int64, `query` str, `split` str, `order` int32 | 30,044 | as `make_splits` |
| `qrels.parquet` | `query_id` int64, `product_id` str, `esci_label` str, `gain` float64 | 601,354 | `query_id`, `product_id` |
| `products.parquet` | `product_id` str, `title` str, `brand` str\|None, `color` str\|None, `bullets` str\|None, `doc_text` str | 1,215,854 | `product_id` |
| `manifest.json` | see §7.3 | — | — |

Rules:
- `queries.query` is the **raw** query string (not normalized). The text a shopper typed is the input.
- `qrels` holds **all** splits, including test. Who may read test rows is decided by the loader in SPEC-04.1
  (`LeakageError`), not here. `gain` comes from `core_types.GAIN` (never re-type the numbers).
- `products`: `title`, `brand`, `color`, `bullets` are passed through `clean_field` (bullets **not** truncated here).
  `title` that was null becomes `""`. For `brand`, `color`, `bullets`, a null source value stays `None`,
  and a value that cleans to `""` also becomes `None` (`core_types.Product` never uses `""` for these).
  `doc_text` is built from the **raw** fields with `build_doc_text` (which cleans them itself), not from the
  already-cleaned columns, because `clean_field` is not idempotent (§10.1 T7). Expect this step to take a minute or two (5 million `clean_field` calls);
  log the time it took.

### 7.3 `manifest.json` and idempotence

```json
{
  "format_version": 1,
  "esci_commit": "7916cdf6ab75a462e77f20ab40428a10923998d5",
  "seed": 42,
  "inputs": {"shopping_queries_dataset_examples.parquet": "4a73…", "...": "..."},
  "rows": {"queries": 30044, "qrels": 601354, "products": 1215854},
  "created_at": "2026-12-05T22:40:00Z"
}
```

`is_up_to_date` is `True` only if `manifest.json` exists, the three parquet files exist, and `format_version`,
`esci_commit`, `seed` and `inputs` are all equal to the current values. `created_at` is ignored.
Bump `FORMAT_VERSION` whenever this section or §3 changes the output, so old processed data is rebuilt.

---

## 8. Data card, CLI, CI fixture

### 8.1 `data/datacard.py` (SPEC-01.5)

```python
def write_data_card(processed: Path, raw: Path, out: Path = Path("docs/DATA_CARD.md")) -> None
```

Reads only `processed/*` plus `raw/shopping_queries_dataset_sources.csv`. Writes Markdown, **generated, never edited by hand**
(first line: `<!-- generated by python -m esci_search.data; do not edit -->`). Sections:

1. **Source:** `esci_commit`, each input file with its sha256 (from `manifest.json`), the license line (Apache-2.0).
2. **Splits:** one row per split: #queries, #judgments, E/S/C/I counts and % (one decimal), judged products per
   query (min / median / p95 / max).
3. **Evaluation subsets** (EVAL_PROTOCOL §3), per split: #queries with IDCG = 0, #discriminative queries.
4. **Query sources:** counts of `source` (from the CSV, joined on `query_id`) per split.
5. **Corpus:** #products, #empty `title`, #`None` brand/color/bullets, `doc_text` length in chars (p50 / p95 / max).
6. **Leakage signal:** number and share of `test` queries whose `normalize_query` text appears among `train` ∪ `dev`
   queries. Reported, never acted on.

Every number is computed from the files: the card contains no hand-typed numbers. It reads test **counts and labels in
aggregate** only, which EVAL_PROTOCOL allows. No system is scored.

### 8.2 `data/__main__.py` (CLI)

```
python -m esci_search.data [--force]                 # download → verify → build → data card
python -m esci_search.data fixture [--out DIR]       # write the CI fixture (§8.3); default tests/fixtures/mini_esci
```

- `configure_logging(json_format=False)` first (plain text for CLIs).
- Default command: `sha = download_all(raw_dir(), checksums=load_checksums(), force=force)`;
  if `not force and is_up_to_date(processed_dir(), seed=get_settings().seed, input_sha256=sha)` → log `"up to date"`
  and exit 0; otherwise `build_processed(...)`, then `write_data_card(...)`.
- Any `EsciError` → print `error: <message>` to stderr, exit **1**. Any other exception is a bug: let it raise.
- Write it as `def main(argv: list[str] | None = None) -> int` plus `if __name__ == "__main__": raise SystemExit(main())`,
  so tests can call `main([...])`.

### 8.3 The CI fixture `tests/fixtures/mini_esci/` (SPEC-00.7, SPEC-08.2)

`fixture` reads `data/processed/` and writes:

| File | Content |
|---|---|
| `queries.parquet` | the 200 `ci_dev` rows of `queries.parquet` (same columns) |
| `qrels.parquet` | their qrels rows |
| `products.parquet` | only the products judged for those queries (same columns) |
| `NOTICE` | "Derived from the Shopping Queries Dataset (amazon-science/esci-data, commit `<sha>`), © Amazon.com, Inc., Apache-2.0. Subset: 200 ci_dev queries." |

These files are **committed** (small: a few MB at most; check with `du -sh` before committing). They let CI run
the relevance gate without downloading 1.1 GB. Regenerate them only when `FORMAT_VERSION` changes.

---

## 9. Provided files

### 9.1 `configs/data_checksums.json` (copy exactly)

```json
{
  "shopping_queries_dataset_examples.parquet": "4a735b693b4a424a6fc67f5be6e4c811495c488bbf66d02a602d308b2744263a",
  "shopping_queries_dataset_products.parquet": "25124442d064d64b26f74082d6fa09438d679efc0c183cf28d19064a2b65a265",
  "shopping_queries_dataset_sources.csv": "a5fed8ecc016443de40bf3c63098f0e3f23bbe4daa4236f1c38b8c3184778c50"
}
```

The two parquet values are the `oid sha256:` lines of the LFS pointers at the pinned commit; all three were confirmed
with `sha256sum` on downloaded copies (2026-12-05).

### 9.2 `Makefile`

Remove `data` from `STUBS` and add:

```make
data: ## download + verify ESCI, build data/processed, write docs/DATA_CARD.md
	uv run python -m esci_search.data
```

(The recipe line starts with a TAB.)

---

## 10. Tests

No unit test touches the network or the real dataset. Build tiny frames in the test, or tiny parquet files in `tmp_path`.
A helper you will want in several files: `make_examples(rows: list[tuple[int, str, str, str, str]])` that builds
an examples DataFrame from `(query_id, query, product_id, esci_label, split)` tuples.

### 10.1 `tests/unit/test_text.py`

| # | Test name | Checks |
|---|---|---|
| T1 | `test_clean_field_table` (parametrize) | every row of the §3.1 table |
| T2 | `test_clean_field_bad_max_chars` | `max_chars=0` → `ValueError` |
| T3 | `test_build_doc_text_table` (parametrize) | both rows of the §3.2 table |
| T4 | `test_build_doc_text_truncates_bullets_only` | a 2,000-char title is kept whole; 2,000-char bullets end up ≤ 1,000 chars |
| T5 | `test_build_doc_text_unknown_field` | `fields=("title", "price")` → `KeyError` |
| T6 | `test_normalize_query` | `"  ＩPhone   13 "` → `"iphone 13"` |
| T7 | `test_clean_field_whitespace_property` (hypothesis) | for any text `s` and `max_chars` in `None \| 1..50`: the output equals its own `.strip()`, contains no `"  "`, no `\n`, `\r`, `\t`, and (if given) has length ≤ `max_chars` |

T7 is a **property test**: hypothesis generates hundreds of strings, including odd Unicode. If it finds a failure it prints
the smallest input that breaks the rule. Write it as `@given(st.text(), st.one_of(st.none(), st.integers(1, 50)))`.

Do **not** test idempotence (`clean_field(clean_field(s)) == clean_field(s)`): it is false, and that is correct.
`"&lt;b&gt;x"` → `"<b>x"` (the seller's literal text) → a second pass would strip it as a tag → `"x"`.
That is why `clean_field` runs **exactly once** per field, in `build.py`, and never on already-processed data.

### 10.2 `tests/unit/test_splits.py`

Use a synthetic frame with 2,000 train queries and 50 test queries (ids chosen non-contiguously, e.g. `range(0, 6000, 3)`).

| # | Test name | Checks |
|---|---|---|
| S1 | `test_deterministic` | same seed twice → `pd.testing.assert_frame_equal` |
| S2 | `test_seed_changes_dev` | seed 42 vs 43 → different dev sets |
| S3 | `test_sizes` | 1,500 dev, 200 ci_dev, 500 train, 50 test |
| S4 | `test_disjoint` | dev ∩ train = ∅, dev ∩ test = ∅, train ∩ test = ∅ |
| S5 | `test_ci_dev_is_first_200_of_dev` | ci_dev ids == dev ids with `order < 200`, and their `order` values are equal |
| S6 | `test_train_plus_dev_is_official_train` | as sets |
| S7 | `test_order_column` | dev `order` is exactly `0..1499`; train/test `order` all `-1`; dtype `int32` |
| S8 | `test_input_row_order_irrelevant` | shuffle the input rows → identical output |
| S9 | `test_too_few_train_queries` | 100 train queries → `DataError` |

### 10.3 `tests/unit/test_load_validation.py`

| # | Test name | Checks |
|---|---|---|
| V1 | `test_valid_frame_passes` | a small valid frame → no error |
| V2…V7 | `test_rule_x1` … `test_rule_x6` | each X rule from §5.3 on a crafted frame → `DataError` whose message contains the rule id and the count |
| V8 | `test_rule_p1`, `test_rule_p2` | the two product rules |
| V9 | `test_error_shows_at_most_5_rows` | 10 bad rows → message contains the count `10` and only 5 example rows |
| V10 | `test_load_examples_filters_and_types` | a tiny examples parquet in `tmp_path` with us/es and small 0/1 rows → only us small rows; `esci_label` is categorical with categories `E,S,C,I`; `query` is a string dtype |
| V11 | `test_load_products_renames_and_filters` | a tiny products parquet → columns exactly `product_id, title, brand, color, bullets`; only `us` rows |
| V12 | `test_missing_file` | `load_examples(tmp_path)` → `DataError` containing `make data` |

### 10.4 `tests/unit/test_download.py`

Monkeypatch `download._open_url` to return `io.BytesIO(payload)`, and pass `checksums` computed from the payloads in the test.

| # | Test name | Checks |
|---|---|---|
| D1 | `test_download_writes_and_returns_hashes` | three fake files (two starting and ending with `PAR1`) → files exist, return value equals the checksums, no `.part` files left |
| D2 | `test_cached_file_not_downloaded_again` | second call with an `_open_url` that raises → no error (cached path) |
| D3 | `test_lfs_pointer_detected` | payload `b"version https://git-lfs.github.com/spec/v1\noid sha256:..."` → `DataError` matching `"LFS"` |
| D4 | `test_parquet_magic_checked` | a `.parquet` payload without `PAR1` at the end → `DataError` |
| D5 | `test_checksum_mismatch_downloaded` | wrong expected hash → `DataError`; `.part` removed; final file absent |
| D6 | `test_checksum_mismatch_cached` | an existing file with wrong content → `DataError` mentioning `--force`; the file is **not** changed |
| D7 | `test_force_redownloads` | existing wrong file + `force=True` → replaced by the correct one |
| D8 | `test_load_checksums_missing_entry` | a JSON file without the sources entry → `DataError` |
| D9 | `test_repo_checksums_file_valid` | `load_checksums(repo_root / "configs/data_checksums.json")` has all 3 names, each 64 lowercase hex chars |
| D10 | `test_file_url_uses_pinned_commit` | `ESCI_COMMIT` is 40 hex chars and appears in `file_url(FILES[0])`; the host is `github.com` |

### 10.5 `tests/unit/test_build_processed.py`

Write tiny raw parquet files into `tmp_path / "raw"`: 1,600 train queries × 2 products, 10 test queries, plus one
`es` row and one `small_version == 0` row that must be dropped. (Fewer than 1,500 train queries cannot be split.)

| # | Test name | Checks |
|---|---|---|
| B1 | `test_outputs_exist_with_columns` | the 3 parquet files + manifest; column names and dtypes as in §7.2 |
| B2 | `test_row_counts_in_manifest_match_files` | |
| B3 | `test_gain_column_matches_core_types` | each `gain == GAIN[esci_label]` |
| B4 | `test_null_brand_stays_none` | a product with `brand=None` → `None` in the output; a title `None` → `""` |
| B5 | `test_up_to_date` | after a build `is_up_to_date` is `True`; with another seed, or one changed input hash, `False` |
| B6 | `test_no_partial_files` | no `*.part` in `out` after a build |

### 10.6 `tests/unit/test_datacard.py`

| # | Test name | Checks |
|---|---|---|
| R1 | `test_card_written` | on the B-test outputs: the file exists, starts with the "generated" comment, contains the commit sha and each section heading |
| R2 | `test_card_deterministic` | written twice → identical bytes |

### 10.7 `tests/data/test_counts.py` (marker `data`, run with `make test-data` after `make data`)

| # | Test name | Checks |
|---|---|---|
| R-1 | `test_official_counts` | from `qrels` + `queries`: US small 29,844 q / 601,354 j; train+dev+ci_dev official train 20,888 / 419,653; test 8,956 / 181,701 |
| R-2 | `test_split_sizes` | train 19,388, dev 1,500, ci_dev 200, test 8,956 queries |
| R-3 | `test_dev_regression` | dev judgments 30,037; first five dev ids `[1018, 28740, 28419, 36262, 76443]` |
| R-4 | `test_products` | 1,215,854 rows; `product_id` unique; every qrels `product_id` is in products |
| R-5 | `test_raw_checksums` | `sha256_file` of each raw file equals `configs/data_checksums.json` |

R-1 and R-2 are the official README numbers. R-3 and R-4 were measured on 2026-12-05 (§1); if R-3 fails, the split
algorithm or numpy's generator changed, and **every dev result is invalid until that is understood**.

---

## 11. Changes to other files in the same PR

| File | Change |
|---|---|
| `docs/specs/01-data.md` | SPEC-01.1–01.6: replace each body with "See `01b-data.md` (normative)." Keep the headings so `SPEC-01.x` links still resolve. |
| `docs/FILE_MANIFEST.md` | add `docs/specs/01b-data.md`, `data/build.py`, `unit/test_build_processed.py`, `unit/test_datacard.py`; `configs/data_checksums.json` purpose: "pinned sha256 of raw ESCI files (from LFS pointers)" |
| `docs/AI_USAGE.md` | entry #5 (HTML regex), see below |
| `Makefile` | §9.2 |

AI_USAGE entry #5: SPEC-01.4 (AI-written) stripped HTML with `<[^>]+>`, which deletes product text that uses `<` as
"less than" (`<220LBS ... >`). Caught by checking the rule against the real US bullets before any code was written.
Fixed with a tag-shaped regex and a unit test row. Lesson: run text-cleaning rules over the real corpus and look at what they remove.

---

## 12. Definition of done

```bash
uv run pytest tests/unit -q          # all pass, still no network
make check                           # ruff, format, mypy strict, unit tests
make data                            # first run: downloads ~1.16 GB, builds, writes docs/DATA_CARD.md
make data                            # second run: "up to date", exits 0 in seconds
make test-data                       # §10.7 passes
uv run python -m esci_search.data fixture
du -sh tests/fixtures/mini_esci      # small enough to commit
```

And these must be true when you read your own code:

- [ ] Nothing in `data/` runs at import time (no download, no file reads).
- [ ] The only network code is `_open_url`.
- [ ] No `np.random.seed`, no `random.` module calls; the only randomness is `default_rng(seed)` in `splits.py`.
- [ ] Every `DataError` message says which file or rule is wrong and how many rows.
- [ ] `git status` shows no `data/` files and no `*.part` files.
- [ ] `docs/DATA_CARD.md` has no hand-typed numbers.
