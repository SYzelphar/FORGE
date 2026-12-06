# 7. Debugging and Code Analysis

This chapter follows one debugging investigation end to end. **Provenance:** recorded on the ShopApp
fixture (`backend/tests/fixtures/sample_repo`) with the real bge models and FORGE's real code. The LLM steps
(plan, draft, judge) were played by the test suite's scripted model, because no Gemini key was available.
So the *wording* of the diagnosis is scripted, but the signal extraction, every tool call, the retrieval,
edit verification, diff, impact analysis and confidence below were computed by FORGE.

## 7.1 The report

ShopApp has a planted bug: `Cart.apply_discount` divides the percentage by 10 instead of 100. The user writes:

> Checkout returns a negative total when a 20% discount is applied.

and pastes:

```
Traceback (most recent call last):
  File "/srv/shop/shopapp/api.py", line 22, in checkout
    total = cart.apply_discount(request.get("discount", 0))
  File "/srv/shop/shopapp/cart.py", line 21, in apply_discount
    return self.subtotal() * (1 - percent / 10)
AssertionError: checkout total -100.0 is negative
```

## 7.2 Intake: from error text to repository locations (deterministic)

`agents/stacktrace.py` runs before any LLM call. Regexes for Python frames (`File "…", line N, in f`) and
Node frames (`at f (file:line:col)`) extract frames. Each machine-specific path is mapped to a repository
file by **longest matching path suffix**: `/srv/shop/shopapp/cart.py` → `shopapp/cart.py`. Frames under
`site-packages` or `node_modules` are marked external. The last `…Error: message` line gives the exception.
Actual output:

| Frame | Function | Repository file |
|---|---|---|
| `/srv/shop/shopapp/api.py:22` | checkout | `shopapp/api.py:22` |
| `/srv/shop/shopapp/cart.py:21` | apply_discount | `shopapp/cart.py:21` |

Exception `AssertionError: checkout total -100.0 is negative`; identifiers `discount`, `checkout`,
`apply_discount`. The debug profile turns these into **seed calls** that run before anything the planner
asks for: `read_file_range` ±15 lines around each repository frame (innermost first), `find_symbol` for the
frame functions, and `search_code` for the error message.

## 7.3 Research: the actual tool calls

| # | Tool | Arguments | Result |
|---|---|---|---|
| 1 | read_file_range | `shopapp/cart.py` 6–36 | Read `shopapp/cart.py:6-31` (clamped to the file) |
| 2 | read_file_range | `shopapp/api.py` 7–37 | Read `shopapp/api.py:7-23` |
| 3 | find_symbol | `apply_discount` | `Cart.apply_discount` (`shopapp/cart.py:17`) |
| 4 | find_symbol | `checkout` | `checkout` (`shopapp/api.py:15`) |
| 5 | search_code | `checkout total -100.0 is negative` | top: `shopapp/api.py:15`, `tests/test_cart.py:4`, … |
| 6 | find_callers | `apply_discount` | 1 resolved call site: `shopapp/api.py:22` in `checkout` |

Two things to notice. Calls 3 and 4 found code already inside E1 and E2, so evidence merging dropped them
as more than 50% overlapping, and the LLM saw no duplicates. Call 6 is the debug profile's automatic
**relationship tracing**: who passes `percent` into the failing function? The evidence ended as E1
`shopapp/cart.py:6-31`, E2 `shopapp/api.py:7-23`, plus four weakly related search hits (`tests/test_cart.py`,
`web/utils.js`, `web/client.ts`). That padding is honest: retrieval returns the top 6 with no relevance
floor (Chapter 11).

## 7.4 From evidence to a root cause

The drafter must return a `DebugDraft`: problem summary, relevant locations, **ranked root-cause
hypotheses** each with reasoning and evidence ids, **proposed edits**, side effects, verification steps,
and claims. The root cause recorded:

> **high** — `apply_discount` divides percent by 10 instead of 100. For percent=20 the multiplier is
> 1 − 20/10 = −1, so the subtotal is negated. **[E1]**

Root causes are passed to the judge as claims of kind **hypothesis**. Here the judge rated the root cause
supported and the factual claim partially supported, so the computed confidence was **medium**.

## 7.5 Proposed fix: a snippet becomes a verified diff

The model never writes a diff (ADR-013). It proposes:

```
file_path:        shopapp/cart.py
original_code:    "        return self.subtotal() * (1 - percent / 10)"
replacement_code: "        return self.subtotal() * (1 - percent / 100)"
```

`agents/edits.py::check_edits` strips any `  42 | ` prefixes the model copied, requires the original text to
occur **exactly once** in the real file (tolerating trailing whitespace only), locates it at line 21,
substitutes it, and produces the diff with `difflib.unified_diff`:

```
--- a/shopapp/cart.py
+++ b/shopapp/cart.py
@@ -18,7 +18,7 @@
         """Return the subtotal after a percentage discount (0-100)."""
         if percent < 0 or percent > 100:
             raise ValueError("percent must be between 0 and 100")
-        return self.subtotal() * (1 - percent / 10)
+        return self.subtotal() * (1 - percent / 100)
```

An edit whose original text is not found, or appears twice, is listed under *Rejected edits* with the reason,
and it counts as a failed deterministic check (see `test_debug_produces_verified_diff_and_impact`). The file
on disk is never modified; the UI marks the fix "not applied to the repository".

## 7.6 Files potentially affected (deterministic impact analysis)

`agents/impact.py` takes each applied edit's line range, finds the innermost symbols it touches
(`Cart.apply_discount`), and follows the index: resolved **callers** of those symbols, plus **importers**
of the file. Actual result:

| File | Why |
|---|---|
| `shopapp/api.py` | calls `Cart.apply_discount`; imports `shopapp/cart.py` |
| `shopapp/cart.py` | modified |
| `tests/test_cart.py` | imports `shopapp/cart.py` |

## 7.7 Evidence versus hypothesis

FORGE keeps three things apart in the result and the UI:

* **Signals and diffs** are computed by FORGE and shown as facts (the frames table, the diff, affected files).
* **Root causes** are hypotheses with a likelihood, each tied to evidence and judged.
* **Claims** carry their kind and verdict, and unverified ones are listed separately.

What the system will not do is present a cause without evidence, or a fix that does not apply.
