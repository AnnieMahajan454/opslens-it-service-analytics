import pandas as pd


class Issues:
    """Collects data-quality findings for one source during a run."""

    def __init__(self, source_name):
        self.source_name = source_name
        self.rows = []

    def add(self, record_key, rule, action, detail=""):
        self.rows.append({
            "source_name": self.source_name,
            "record_key": None if record_key is None else str(record_key)[:100],
            "rule": rule,
            "action": action,
            "detail": detail,
        })

    def count(self, action=None):
        return sum(1 for r in self.rows if action is None or r["action"] == action)

    def to_frame(self):
        return pd.DataFrame(self.rows, columns=["source_name", "record_key", "rule", "action", "detail"])


def reject(df, mask, issues, key_col, rule, detail):
    """Log every row where `mask` is true as rejected and return the rest."""
    for key in df.loc[mask, key_col]:
        issues.add(key, rule, "rejected", detail)
    return df[~mask]


def drop_duplicate_keys(df, key_col, issues):
    """Exact duplicate rows are dropped quietly (logged as fixed). Rows that share
    a key but differ in content are ambiguous, so every copy is rejected."""
    exact = df.duplicated(keep="first")
    for key in df.loc[exact, key_col]:
        issues.add(key, "duplicate_row", "fixed", "exact duplicate removed")
    df = df[~exact]

    conflicting = df.duplicated(subset=[key_col], keep=False)
    return reject(df, conflicting, issues, key_col, "conflicting_duplicate_key",
                  "same key with different values; all copies rejected")
