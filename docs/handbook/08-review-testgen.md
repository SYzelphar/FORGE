# 8. Code Review and Test Generation

## 8.1 Code review

**Input.** An indexed file (optionally a line range, at most 400 lines) or a pasted snippet with a language,
plus an optional focus. `ReviewRequest` requires exactly one of the two.

**Intake (deterministic).** The target code becomes the first evidence items (120-line pieces). For Python,
`parsing/python_analysis.py::run_static_rules` walks the `ast` of the whole file and keeps findings inside
the range:

| Rule | Detects | Category / severity |
|---|---|---|
| bare-except | `except:` | error handling / medium |
| swallowed-exception | `except Exception: pass` | error handling / medium |
| mutable-default | `def f(x=[])`, `{}`, `set()`, `list()` | logic / medium |
| eval-exec | `eval(...)`, `exec(...)` | security / high |
| shell-true | `subprocess.run(..., shell=True)` (and call/Popen/…) | security / high |
| pickle-load | `pickle.load(s)` | security / high |
| yaml-load | `yaml.load` without a `Loader` | security / medium |
| none-equality | `x == None` | maintainability / low |

These findings are **confirmed by construction**: the AST proves the construct exists. A seed call fetches
the file's dependencies (who imports it). The planner then adds context, such as definitions of the
functions it calls.

**Draft.** `ReviewDraft.findings`: each finding has a title, category (logic, assumption, error handling,
security, performance, maintainability, edge case), severity, the model's status (confirmed or potential),
`file_path` and line range, a **verbatim `code_quote`**, an explanation, a suggestion and evidence ids.

**Verification and classification.**

1. The cited lines must be inside the file, and the quote (whitespace-normalised) must appear in those
   lines ±2. Otherwise it is an error-level issue.
2. Each finding is judged as a claim (fact if the model said confirmed, hypothesis if potential).
3. A finding is **confirmed** only if it came from an AST rule, **or** the model marked it confirmed **and**
   its quote was verified **and** the judge rated it supported. Everything else is a **potential risk**,
   and a downgrade states why ("quoted code not found at the cited lines").

Tested with the fixture's `cart.py` (`test_review_separates_confirmed_from_potential`): the AST rules
confirm the mutable default and the bare except; the real discount bug is confirmed through quote plus
judge; an invented `os.system(user_input)` finding is downgraded because its quote does not exist.

## 8.2 Test generation

**Target selection.** The user picks a Python function, method or class from the symbol index (the UI's
symbol search). Non-Python targets are refused with a clear message (a documented scope limit).

**Intake.** The implementation becomes the first evidence. The **import path is computed, not guessed**:
`import_resolver.importable_module_name` walks package roots, so `src/requests/auth.py` becomes
`requests.auth` with `src` added to `sys.path`, and the prompt pins `from requests.auth import …`. Seed calls
fetch callers (how it is used) and existing tests (fixtures and conventions).

**Draft.** `TestGenDraft`: target summary, planned cases (normal, edge, error), a complete pytest module,
assumptions, the expected behaviours as claims with evidence, and `suspected_bugs`. The instructions forbid
network access, sleeps and invented APIs, and say plainly the tests have not been run.

**Where expected values come from (ADR-023).** From the target's *contract* (docstring, name, parameter
names, how callers use the result), never from its own expression: a test that restates the code cannot
catch a bug in it. That rule came from a live run. Told to make "every assertion follow from code", the
model tested the planted `percent / 10` bug in `Cart.apply_discount` by asserting
`50.0 * (1 - 100 / 10)`, and all five tests passed. When the code contradicts its contract, the test for the
documented behaviour is allowed to fail and the contradiction goes into `suspected_bugs`.

**Validation before anyone can run it** (`validate_generated_tests`):

* the module must parse (`ast.parse`) and define `test*` functions;
* every `from <repository module> import X` is checked by parsing *that module's* source for top-level
  names (definitions, assignments, re-exports), so `from shopapp.cart import discount_helper` is an error;
* not importing the target module is a warning.

The result is stored as a **generated_tests** row and shown in an editor. User edits are re-validated by
`PUT /api/generated-tests/{id}`. The execution status is literally `not_run` until a sandbox run exists.

## 8.3 Execution and how results are verified

Execution starts only from `POST /api/generated-tests/{id}/run` (the Run button), refuses tests with
validation errors (422), and refuses outright without Docker (503) — there is no fallback. The test file is
written to `data/sandbox/<repo>/tests/<id>/` (never into the repository, so existing test files cannot be
overwritten) and run as:

```
docker run --rm --network none --memory 1g --memory-swap 1g --cpus 1.0 --pids-limit 256 --read-only
  --tmpfs /tmp:rw,noexec,nosuid,size=128m --cap-drop ALL --security-opt no-new-privileges --user 10001:10001
  --mount type=bind,source=<repo>,target=/workspace/repo,readonly
  --mount type=bind,source=<tests>,target=/workspace/forge_tests,readonly
  --mount type=bind,source=<out>,target=/workspace/out
  forge-runner:py312 python -m pytest /workspace/forge_tests/<file> -q -rA -p no:cacheprovider
  --rootdir /workspace/forge_tests --junitxml=/workspace/out/junit.xml
```

**Results are what pytest reported, never what the model predicted.** The JUnit XML is parsed
(size-capped) into per-test outcomes and messages; pytest's exit code is translated (0 all passed, 1 some
failed, 2 interrupted, 3 internal error, 4 usage error, 5 no tests collected); a host-side timeout kills the
container and reports `timeout`. stdout and stderr (truncated) and the exact command are stored with the run.
The same runner executes the repository's own tests (`POST /test-runs`). An optional, explicit
*Install dependencies* step is the only sandbox call with network access: it installs only plain PyPI
requirements, and only as pre-built wheels.

**Verification status:** command construction, exit-code mapping, requirement filtering and JUnit parsing
are unit-tested, as is the API's refusal without Docker. Live on Docker Desktop 29.10.1,
`scripts/verify_sandbox.py` runs probe tests through `sandbox.run_pytest`. All 10 escape attempts were
blocked: network, DNS, writes to the repository or root filesystem, root, capabilities, privilege
escalation, executing from `/tmp`. The memory and pid limits were present. A 10 s limit killed a sleeping
test, with no container left behind. A negative control under Docker's defaults fails the 7 non-network
probes, which shows the probe can fail. Generated tests and the repository's own tests ran end to end
(EVALUATION §8). The live runs found two defects, both fixed: an all-passed run was labelled "unexpected
exit code", and generated tests that copied the implementation passed despite the planted bug (ADR-023).
