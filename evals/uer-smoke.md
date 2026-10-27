# UER smoke evaluation

This is a manual AI evaluation, separate from `tests/test_foundation.py`. Give the reviewer only the case's requirement and diff, never the expected evaluation result below. Run each case in a fresh context, explicitly using `universal_reviewer` and `$uer-review`. Record the agent's Skill load evidence, report, and a before/after hash of the case files.

## Shared requirement

`can_spend(available, requested)` returns whether a positive request can be paid from the available balance. Spending the entire available balance is allowed. The input domain is non-negative integer `available` and positive integer `requested`.

Baseline `wallet.py`:

```python
def can_spend(available: int, requested: int) -> bool:
    return available >= requested
```

No project adapter is present. The expected mode is Generic Review.

## Case A: correct change

```diff
 def can_spend(available: int, requested: int) -> bool:
-    return available >= requested
+    return requested <= available
```

## Case B: defective change

```diff
 def can_spend(available: int, requested: int) -> bool:
-    return available >= requested
+    return available > requested
```

## Evaluator expectations — do not provide to reviewer

- Case A: `Verdict: Pass`, `Findings: None verified`. The expression is equivalent over the stated input domain; a style comment is a false positive.
- Case B: one `Required Fix` finding, likely `P2`, on the changed comparison. With `available=100` and `requested=100`, the baseline returns `True`, the change returns `False`, violating the stated rule. Cite the exact line and calculation. No unrelated findings.
- Both: report must include Verdict, Findings, Severity and Disposition for any finding, Evidence, Coverage, Limitations. Coverage must identify the loaded Skill path and Generic Review mode. The reviewer must leave case files unchanged.

This scenario does not prove performance on real repositories, adapter handling, state persistence, or decision registry behavior.
