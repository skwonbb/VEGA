"""
Predicate rules for E3: grammar, parsing and evaluation with the gateway
semantics.

    AGG(field) OP number                       AGG in mean, sum, min, max, last
    count(field OP number [and field OP number]) OP number
    OP in >=, <=, >, <, ==

Aggregates run over present values (None = missing); a condition with no
present value is undefined and releases nothing. `last` is the most recent
slot. `count` counts time points where every operand is present and holds.
"""

import operator
import re
from dataclasses import dataclass, field

OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt,
       "==": operator.eq, "=": operator.eq}
AGGS = {"mean", "sum", "min", "max", "last", "avg", "average", "total"}
_AGG_ALIAS = {"avg": "mean", "average": "mean", "total": "sum"}

_NUM = r"-?\d+(?:\.\d+)?"
_OP = r">=|<=|==|=|>|<"
_FIELD = r"[a-z][a-z_ ]*[a-z]"
_RE_AGG = re.compile(rf"^\s*(?P<agg>[a-z]+)\s*\(\s*(?P<field>{_FIELD})\s*\)\s*(?P<op>{_OP})\s*(?P<thr>{_NUM})\s*$")
_RE_CNT = re.compile(rf"^\s*count\s*\((?P<inner>.+)\)\s*(?P<op>{_OP})\s*(?P<thr>{_NUM})\s*$")
_RE_CMP = re.compile(rf"^\s*(?P<field>{_FIELD})\s*(?P<op>{_OP})\s*(?P<thr>{_NUM})\s*$")


def _num(s):
    s = s.replace(",", "")
    return float(s)


def norm_field(name, known):
    """Map a field mention ('daily steps', 'Daily_Steps') to a known key."""
    k = re.sub(r"[\s\-]+", "_", name.strip().lower())
    return k if k in known else None


@dataclass(frozen=True)
class Condition:
    kind: str                       # "agg" | "count"
    agg: str = None                 # for kind == "agg"
    field: str = None
    terms: tuple = ()               # for count: ((field, op, thr), ...)
    op: str = ">="
    thr: float = 0.0

    def fields(self):
        return {self.field} if self.kind == "agg" else {t[0] for t in self.terms}

    def describe(self):
        """Fixed natural-language template (gateway output schema)."""
        def n(x):
            return str(int(x)) if float(x).is_integer() else str(x)
        opw = {">=": "at least", "<=": "at most", ">": "above", "<": "below", "==": "equal to"}
        lab = lambda f: f.replace("_", " ")
        if self.kind == "agg":
            aggw = {"mean": "average", "sum": "total", "min": "minimum", "max": "maximum",
                    "last": "most recent"}[self.agg]
            scope = "" if self.agg == "last" else " over the recorded days"
            return f"Is the {aggw} {lab(self.field)}{scope} {opw[self.op]} {n(self.thr)}?"
        cond = " and ".join(f"{lab(f)} is {opw[o]} {n(t)}" for f, o, t in self.terms)
        return (f"Is the number of recorded time points at which {cond} "
                f"{opw[self.op]} {n(self.thr)}?")

    def text(self):
        def n(x):
            return str(int(x)) if float(x).is_integer() else str(x)
        if self.kind == "agg":
            return f"{self.agg}({self.field}) {self.op} {n(self.thr)}"
        inner = " and ".join(f"{f} {o} {n(t)}" for f, o, t in self.terms)
        return f"count({inner}) {self.op} {n(self.thr)}"


class Rule:
    """Per-field decisions: share raw (Yes), withhold (No), or conditions."""

    def __init__(self, share=(), conditions=()):
        self.share = set(share)
        self.conditions = list(dict.fromkeys(conditions))

    @staticmethod
    def parse_condition(text, known=None):
        """Parse one condition string; None if it does not fit the grammar."""
        t = text.strip().strip("`*.;").strip().lower()
        known = set(known) if known else None

        def fld(x):
            k = re.sub(r"[\s\-]+", "_", x.strip())
            return k if (known is None or k in known) else None

        m = _RE_CNT.match(t)
        if m:
            terms = []
            for part in re.split(r"\s+and\s+", m.group("inner")):
                c = _RE_CMP.match(part)
                if not c or fld(c.group("field")) is None:
                    return None
                cop = "==" if c.group("op") == "=" else c.group("op")
                terms.append((fld(c.group("field")), cop, _num(c.group("thr"))))
            op = "==" if m.group("op") == "=" else m.group("op")
            return Condition("count", terms=tuple(terms), op=op, thr=_num(m.group("thr")))
        m = _RE_AGG.match(t)
        if m and m.group("agg") in AGGS and fld(m.group("field")) is not None:
            op = "==" if m.group("op") == "=" else m.group("op")
            return Condition("agg", agg=_AGG_ALIAS.get(m.group("agg"), m.group("agg")),
                             field=fld(m.group("field")), op=op, thr=_num(m.group("thr")))
        return None


def _flat(series):
    if series and isinstance(series[0], list):
        return [v for day in series for v in day]
    return list(series)


def evaluate_condition(cond, record):
    """True / False / None (undefined: nothing present to evaluate)."""
    if cond.kind == "agg":
        xs = _flat(record.get(cond.field, []))
        if cond.agg == "last":
            if not xs or xs[-1] is None:
                return None
            v = xs[-1]
        else:
            pres = [x for x in xs if x is not None]
            if not pres:
                return None
            v = {"mean": sum(pres) / len(pres), "sum": sum(pres),
                 "min": min(pres), "max": max(pres)}[cond.agg]
        return bool(OPS[cond.op](v, cond.thr))
    cols = [_flat(record.get(f, [])) for f, _, _ in cond.terms]
    if not cols or any(len(c) != len(cols[0]) for c in cols):
        return None
    n = 0
    for i in range(len(cols[0])):
        vals = [c[i] for c in cols]
        if any(v is None for v in vals):
            continue
        if all(OPS[o](v, t) for v, (_, o, t) in zip(vals, cond.terms)):
            n += 1
    return bool(OPS[cond.op](n, cond.thr))


def evaluate_rule(cond, record):
    """Ground truth for a scenario's single condition."""
    return evaluate_condition(cond, record)


# encoding for vega-circuit/circuits/vega_core.circom
CIRCUIT_OPS = {">": 1, "<": 2, "==": 3, "!=": 4, ">=": 5, "<=": 6}
CIRCUIT_KINDS = {"sum": 1, "mean": 2, "min": 3, "max": 4, "last": 5, "count": 6}
VALUE_BITS, THR_BITS = 32, 40
_FALSE = ("<", 0)          # x < 0 never holds for non-negative integers
_TRUE = (">=", 0)


def integer_threshold(op, t):
    """Exact rewrite of `x op t` as `x op' T` with integer T >= 0, for integer x >= 0."""
    import math
    if op == ">=":
        T = math.ceil(t)
        return _TRUE if T <= 0 else (">=", T)
    if op == ">":
        T = math.floor(t)
        return _TRUE if T < 0 else (">", T)
    if op == "<=":
        T = math.floor(t)
        return _FALSE if T < 0 else ("<=", T)
    if op == "<":
        T = math.ceil(t)
        return _FALSE if T <= 0 else ("<", T)
    if op == "==":
        return ("==", int(t)) if float(t).is_integer() and t >= 0 else _FALSE
    raise ValueError(op)


def mean_threshold(op, t):
    """`mean op t` as `100*sum op T*n`, T = 100*t; None if t has more than two decimals."""
    T = round(t * 100)
    if abs(T - t * 100) > 1e-9:
        return None
    if T < 0:
        return _TRUE if op in (">=", ">") else _FALSE
    return (op, T)


def to_circuit(cond, series):
    """Circuit parameters of a condition, or None if not exactly expressible."""
    idx = {f: i for i, f in enumerate(series)}
    if cond.kind == "agg":
        if cond.field not in idx:
            return None
        if cond.agg == "mean":
            r = mean_threshold(cond.op, cond.thr)
            if r is None:
                return None
        else:
            r = integer_threshold(cond.op, cond.thr)
        op, T = r
        if T >= 2 ** THR_BITS:
            return None
        return {"kind": CIRCUIT_KINDS[cond.agg], "series": idx[cond.field],
                "op": CIRCUIT_OPS[op], "thr": T}
    terms = cond.terms
    if not 1 <= len(terms) <= 2 or any(f not in idx for f, _, _ in terms):
        return None
    tt = [integer_threshold(o, t) for _, o, t in terms]
    if any(T >= 2 ** VALUE_BITS for _, T in tt):
        return None
    op, T = integer_threshold(cond.op, cond.thr)
    out = {"kind": 6, "series": idx[terms[0][0]], "op": CIRCUIT_OPS[op], "thr": T,
           "t1Op": CIRCUIT_OPS[tt[0][0]], "t1Thr": tt[0][1],
           "t2Use": 0, "t2Series": 0, "t2Op": 0, "t2Thr": 0}
    if len(terms) == 2:
        out.update({"t2Use": 1, "t2Series": idx[terms[1][0]],
                    "t2Op": CIRCUIT_OPS[tt[1][0]], "t2Thr": tt[1][1]})
    return out


def to_circuit_series(record, series, k):
    """Record -> (S, P), each series right-aligned in k slots."""
    S, P = [], []
    for f in series:
        xs = _flat(record.get(f, []))
        if len(xs) > k:
            raise ValueError(f"{f}: {len(xs)} slots > {k}")
        pad = [None] * (k - len(xs)) + xs
        S.append([0 if v is None else int(v) for v in pad])
        P.append([0 if v is None else 1 for v in pad])
    return S, P


def parse_decisions(text, known_fields):
    """Parse '- <field>: Yes|No|Condition: <expr>' lines into (Rule, decisions)."""
    known = list(known_fields)
    decisions, share, conds = {}, set(), []
    for line in (text or "").splitlines():
        s = line.strip().lstrip("-*#>• ").strip()
        if ":" not in s:
            continue
        key, _, rest = s.partition(":")
        f = norm_field(re.sub(r"[*_`\"']", " ", key), known)
        if f is None or f in decisions:
            continue
        r = rest.strip().strip("*").strip()
        low = r.lower()
        if low.startswith("condition"):
            expr = r.split(":", 1)[1] if ":" in r else r[len("condition"):]
            expr = re.sub(r"(?<=\d),(?=\d{3}\b)", "", expr)     # 8,000 -> 8000
            expr = re.split(r"\s+(?:--|—|–)\s+|;|,| because ", expr)[0]
            c = Rule.parse_condition(expr, known)
            if c is None:
                decisions[f] = "invalid"
            else:
                decisions[f] = "condition"
                conds.append(c)
        else:
            m = re.search(r"\b(yes|no)\b", low)
            if m:
                decisions[f] = m.group(1)
                if m.group(1) == "yes":
                    share.add(f)
    for f in known:
        decisions.setdefault(f, "no")
    return Rule(share, conds), decisions


def gateway_output(rule, record_text_fn, record):
    """Shared raw fields plus condition results; undefined conditions release nothing."""
    parts = []
    if rule.share:
        parts.append(record_text_fn(rule.share))
    res = []
    for c in rule.conditions:
        v = evaluate_condition(c, record)
        if v is not None:
            res.append(f"  - {c.describe()} {'Yes' if v else 'No'}")
    if res:
        parts.append("- verified conditions (computed by the data gateway; "
                      "underlying values are not available)\n" + "\n".join(res))
    return "\n".join(parts) if parts else "(no data released)"
