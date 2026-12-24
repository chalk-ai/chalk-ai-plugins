# Compare two Chalk result tables

Inspect each table's `column_names`. Named scores can use `<name>_value`.
Scalar scorers can use `scorer_<id>` directly. Map these IDs through each
definition's scorers and confirm the recorded function versions before
pairing. Do not match by column position.

`cc.DatasetClient().read(run.result_dataset)` loads the entire table. Use
an authorized export for large or restricted datasets. The example assumes
both tables retain `output_error` and a scorer error column. If those were
omitted, get counts or full columns before claiming error-free coverage.

```python
from math import isfinite
from statistics import fmean


def paired_means(baseline, candidate, case_key, scorer, candidate_scorer=None):
    def scores(table, stem):
        value = stem if stem in table.column_names else f"{stem}_value"
        error = f"{stem}_error"
        result = {}
        for row in table.select([case_key, value, "output_error", error]).to_pylist():
            key = row[case_key]
            if key is None or key in result:
                raise ValueError("Choose a unique, non-null case key")
            score = row[value]
            ok = row["output_error"] is None and row[error] is None
            result[key] = score if ok and score is not None and isfinite(score) else None
        return result

    a = scores(baseline, scorer)
    b = scores(candidate, candidate_scorer or scorer)
    pairs = [k for k in a.keys() & b.keys() if a[k] is not None and b[k] is not None]
    if not pairs:
        raise ValueError("No comparable scored cases")
    before, after = fmean(a[k] for k in pairs), fmean(b[k] for k in pairs)
    return len(pairs), before, after, after - before
```

Check the helper on a table compared to itself. The paired count should
equal its valid rows and the delta should be zero. Shuffle the second table
to check that row order cannot affect the comparison. Count exclusion
reasons and unmatched keys separately before interpreting the means.
