# Language: measure the model path and decide when to trust a model's dialect answer

- **Issue:** #191 (kata hkp3)
- **Status:** Draft
- **Kind / product:** foundations · platform (bug)
- **Modules touched:** `platform/modules/language`, `platform/modules/inference` (one optional request field), `platform/scripts`
- **Plan item:** none in `docs/PLAN.md` (closest: S1-08 Langue at `docs/PLAN.md:88`, D2-08 Mesure at `docs/PLAN.md:140`)
- **Base:** `origin/main` at `ceb4a21`
- **Branch / worktree:** `issue-191-language-model-trust`, `/mnt/c/Users/yager/Desktop/projects/hackathons/AFI-wt/issue-191-language-model-trust`
- **Date:** 2026-11-29

## Context

The language module detects the language and Maghrebi dialect of a text in code first, and asks a model only when the
code is not confident. A real-model run on 2026-11-28 (posted on #189) used LunaRoute `glm-5.3-flash` with reasoning
off and verbalized decide, on the repository's own 180 synthetic labelled sentences at level `public`. It found two
problems:

1. **The self-test cannot measure a model.** `evaluate_detection` calls `detect` without a data level, so the text
   counts as confidential and an external model is refused. The self-test's model path therefore measured the code
   only, and nothing in its report said so.
2. **The model path makes the module worse where it matters.** Of 52 low-confidence plain items, 40 model calls
   answered and 12 hit the call budget. Accuracy changed as follows:

   | Variety | Code only | Code + model | Confident errors with the model |
   | --- | --- | --- | --- |
   | aeb | 7/14 | 10/14 | 2 |
   | arq | 12/14 | 10/14 | 0 |
   | ayl | 2/14 | 1/14 | 5 |

   The code path alone had 0 confident errors. The project's rule is that a confident error is worse than a
   low-confidence answer.

This plan does three things. It lets the self-test run the model path at an explicit level, and makes the report say
what the model calls actually did. It replaces today's single adoption rule with named policies, measured side by side
on the same model answers, and switches the default to the policy that cannot add a confident error. It makes the
detection budget a real end-to-end deadline, and records the timeout rate the module should run at. The labelled
sentences are synthetic and public. A native speaker has not reviewed the dialect sentences yet, so every dialect
number here is provisional.

## Current state

All paths are relative to `platform/`.

**Detection and adoption**

- `modules/language/contract.py:106`: `detect(text, *, level=None, use_model=True) -> Detection`.
- `Detection` fields (`contract.py:41-49`): `language`, `script`, `confidence`, `low_confidence`, `decided_by`,
  `model_status`, `mixed`, and `model_choice` ("what the model chose, recorded even when not adopted").
- `ModelStatus` (`contract.py:27`) has nine values: `not_needed`, `not_allowed`, `used`, `rejected`, `overruled`,
  `unavailable`, `blocked`, `timeout`, `busy`.
- Code confidence (`modules/language/detection.py:158-180`):
  - The ranking is `order = sorted(candidates, key=(-effective, index))`. When two dialects tie, `top` becomes the
    standard language of the script.
  - `code_conf = (top_score/total) * min(1, top_score/EVIDENCE_FULL)`, then capped by `cap`. The cap is
    `SHORT_CAP` (0.5) for fewer than 3 words, and `MIXED_CAP` (0.5) for a dialect with weak cues.
  - `strong = top_score >= 3.0 and share >= 0.6`.
  - `order`, `effective`, `scores`, `strong` and `cap` are locals: nothing returns the code's ranking.
- The low-confidence line is `low_confidence = confidence < CONFIDENT_AT` (`detection.py:185`), with
  `CONFIDENT_AT = 0.6` and `MODEL_ACCEPT_AT = 0.5` (`detection.py:21-22`).
- When the model is consulted (`detection.py:188-202`):
  - It is consulted only when `code_conf < CONFIDENT_AT` and `use_model` is set.
  - The options offered are every candidate with a raw score above 0, or the whole script's candidate list when
    fewer than two scored. They are sorted alphabetically (`detection.py:193-194`).
  - Any status other than `used` keeps the code answer, with that status.
- The adoption rule `_adopt` (`detection.py:205-220`), in order:
  1. A choice outside the options is `rejected`.
  2. When the model disagrees with a code top that has evidence, `code_conf` is capped at `MIXED_CAP`.
  3. A probability below `MODEL_ACCEPT_AT` is `rejected`.
  4. A disagreement with `strong` code evidence is `overruled`.
  5. Otherwise the choice is adopted: `result(choice, min(probability, cap), "model", "used", choice)`
     (`detection.py:220`).
- **How confident errors arise.** A model that agrees with a wrong code top, or that answers when the code has no
  evidence (`top_score == 0`), gets confidence `min(probability, 1.0)`. With a verbalized probability of 0.9 that is a
  confident answer. The tests pin this today:
  - `modules/language/tests/test_detection_model.py:63` asserts `confidence == 0.9 and not low_confidence` for an
    adopted choice.
  - `:169` asserts `agree.confidence == 0.99 and not agree.low_confidence`.
  - `:176` asserts the same for the case with no code evidence.
- Nothing treats `arq` or `ayl` differently, and nothing checks the model's choice against the code's ranking.

**Self-test**

- `modules/language/evaluation.py:14`: `evaluate_detection(items, *, use_model=False)`.
- It calls `detect(item.text, use_model=use_model)` with no level (`evaluation.py:18`).
- `path` is `"code_and_model" if use_model` (`evaluation.py:31`), whatever the calls returned. `model_status` and
  `decided_by` are discarded.
- `DetectionReport` (`contract.py:98-103`) has `kind`, `path`, `per_variety`, `per_kind` and `overall`.
  `VarietyScore` (`contract.py:91`) has `n`, `correct`, `accuracy` and `confident_errors`.
- Contract and service:
  - `contract.py:146`: `evaluate_detection(items, *, use_model=False)`.
  - `modules/language/service.py:30`: the same signature.
  - `README.md:16` documents it.
- Gate rule for a missing level (`kernel/data_levels.py`, and `modules/inference/gate.py:41-62`):
  - `level=None` counts as `confidential`.
  - `lunaroute.chat` has clearance `internal` (`modules/inference/registry.yaml:3-13`), so it is never eligible for
    confidential text, and the call ends `blocked`.
  - The language README states this at `modules/language/README.md:52`.

**Budget**

- Language-side budgets (`modules/language/inference_port.py:28-34`): `MAX_MODEL_CALLS = 8`,
  `DETECT_BUDGET_S = 3.0`, `REFINE_BUDGET_S = 10.0`, `REWRITE_BUDGET_S = 20.0`, and a pool and semaphore of 8.
- `_run` (`inference_port.py:49-69`):
  - It returns `busy` when no slot is free.
  - It returns `timeout` when `future.result(timeout=budget_s)` expires. It then calls `future.cancel()`, which does
    not stop a running thread, and the slot is freed only when the call ends (`add_done_callback`).
- `call_decide` (`inference_port.py:72-85`) builds a `DecideRequest` with no deadline.
- `DecideRequest` (`modules/inference/contract.py:129-135`) has no `deadline_s` field. `GenerateRequest` has one
  (`contract.py:123`).
- The service already applies a request's `deadline_s` to the whole call, for any operation:
  - `modules/inference/service.py:470-472`: `getattr(request, "deadline_s", None)` caps `policy.call_s`.
  - The cache key excludes it (`service.py:493`).
- Without a deadline, a `live` task's call can run for up to `live_call_s = 60` s (`kernel/config.py:101`). That is
  20 times the 3 s the language module waits.
- Verbalized decide sends `max_tokens=200` and asks for a JSON object mapping each option letter to a probability
  (`modules/inference/service.py:~325`, `modules/inference/decisions.py:36-50`). So a decide answer is longer than
  the one-word answer behind the 0.7 s latency figure.
- Arithmetic from #189: 122 items took 113 s, against about 0.2 s for the code path. Spread over 52 calls, that is
  about 2.2 s per call, and about 1.9 s per answered call once the 12 calls capped at 3 s are taken out.

**Tests and tools**

- The only self-test of the model path is `modules/language/tests/test_accuracy.py:120`
  (`test_reverse_cases_with_wrong_model`). It monkeypatches `inference.decide` and runs on the mixed kinds only.
- No test runs `evaluate_detection` with a level, and none runs the plain dialect items through a model.
- `modules/language/tests/test_inference_wiring.py:96`: `_run(tmp_path, model, level, reply, script)` runs a
  subprocess against the real inference gate, with a fake provider and pinned settings.
- `scripts/tapra_live_check.py` is the precedent for a manual real-call script. Pytest never collects it, because
  `pyproject.toml:63` sets `norecursedirs = ["scripts", ...]`.

**What does not exist**

- No `level` parameter on `evaluate_detection`, and no count of model statuses in the report.
- No exposed code ranking, no "top two" notion, and no per-variety rule.
- No policy switch: `_adopt` is the only adoption rule.
- No comparison of adoption rules on the same model answers.
- No `deadline_s` on `DecideRequest`.
- No real-model measurement script for the language module, and no record of decide latency anywhere.
- No fake that answers each item by its label, either right or wrong.
- No `NotImplementedError` stubs in either module.

## Approach

### 1. An explicit level in the self-test, and a report that says what the model did

- `evaluate_detection(items, *, use_model=False, level=None)`. The default is unchanged.
- The level is forwarded to every `detect` call.
- A value outside `DataLevel` raises `ValueError`. These are self-test functions, so raising is right; `detect` itself
  still never raises.
- `DetectionReport` gains two fields:
  - `policy: AdoptionPolicy | None = None`: `None` on the code path.
  - `model_status_counts: dict[str, int] = {}`: one count per `ModelStatus` seen over all items.
- **Rule:** a self-test run of the model path reports how many calls were `used`, `blocked`, `timeout`, `busy`,
  `unavailable`, `rejected`, `overruled` or `not_trusted`, so a run whose calls were all refused can no longer pass
  for a model measurement. Tests: `test_unlabelled_level_is_blocked_and_counted` and
  `test_public_level_reaches_the_model` in `test_inference_wiring.py`, which go through the real gate.

### 2. Named adoption policies, measured on the same answers

- `detect` is split into three internal steps:
  1. `_analyse(text) -> _Analysis | Detection`: the code result, its ranking and caps. It returns a final
     `Detection` for empty or letter-less text.
  2. `_consult(analysis, text, level) -> (decision, status)`: at most one model call.
  3. `_settle(analysis, decision, status, policy) -> Detection`: applies one policy.
- `detect` uses the module's default policy.
- The comparison calls `_consult` once per item and `_settle` once per policy. So every policy is judged on the very
  same model answers, which is what "measure each option on the same set" needs when the model is not deterministic.

The policies (a `Literal` in the contract, `AdoptionPolicy`):

| Policy | Rule on top of the existing checks (invalid choice, probability below 0.5, strong evidence) |
| --- | --- |
| `record_only` | The model's choice is recorded in `model_choice`. It is never adopted. |
| `unguarded` | Today's rule, unchanged. It is kept as the measured baseline. |
| `keep_low` | Adopted, but the confidence is at most `KEEP_LOW_CAP = 0.5`. That is strictly below `CONFIDENT_AT`, so a model's answer is never confident. |
| `top_two` | Adopted only if the choice is among the code's top two (defined below). |
| `no_arq_ayl` | Not adopted when the model's choice, or the code's top, is `arq` or `ayl`. |
| `guarded` | `top_two`, `no_arq_ayl` and `keep_low` together. **The new default.** |

**Definitions**, stated so that tests can attack them:

- **Code's top two.** Take `positive`, the candidates with `effective > 0` in ranking order.
  - If `positive` is empty, the code has no evidence and any offered option is allowed.
  - Otherwise the threshold is the effective score of `positive[1]`, or of `positive[0]` if there is only one
    candidate. The allowed set is every candidate in `positive` whose effective score reaches the threshold. Ties at
    the second level are therefore all included, and two tied dialects are both allowed.
  - `top` is always allowed, so the model can agree with the code's own answer.
- **Order of checks**, for each policy:
  1. Invalid choice: `rejected`.
  2. Probability below `MODEL_ACCEPT_AT`: `rejected`.
  3. Disagreement with strong evidence: `overruled`.
  4. The policy's guard fails (`record_only`, `top_two`, `no_arq_ayl`): `not_trusted`, a new `ModelStatus` value.
  5. Adopt.

  A refused answer keeps the code answer and its code confidence, and records `model_choice`.
- **Adopted confidence:** `min(probability, cap)`, and also at most `KEEP_LOW_CAP` under `keep_low` and `guarded`.
  `decided_by` is `"model"` and the status is `used`. That includes a model agreeing with `top`.
- The existing reduction of `code_conf` when the model disagrees with an evidenced top (`detection.py:213-215`) stays,
  for every policy.

**Rules, each with a test:**

- Under `guarded` and `keep_low`, no result decided by the model has `low_confidence == False`, whatever the model
  answers. Tests: `test_keep_low_never_confident` (unit), and
  `test_liar_model_adds_no_confident_error_under_guarded` (the whole set).
- Under `guarded` and `no_arq_ayl`, the `correct` count of the items whose true label is `arq` or `ayl` equals the
  code-only count, whatever the model answers. The reasoning:
  - A code-right item has `top` equal to `arq` or `ayl`, so the guard keeps it.
  - A code-wrong item could become right only through a choice of `arq` or `ayl`, which the guard refuses.

  Test: `test_liar_model_cannot_change_arq_or_ayl_correct_counts`.
- Only under `guarded`, the whole `VarietyScore` of `arq` and `ayl` (including `confident_errors`) equals code-only.
  `no_arq_ayl` alone does not give this:
  - the evaluation groups by the true label (`evaluation.py:18-22`);
  - an `ayl` sentence the code wrongly labels `ar` can be adopted with the model agreeing on `ar`, which lifts a
    wrong answer to confident.

  The audit's probe found 1 `arq` and 11 `ayl` confident errors from the liar under `no_arq_ayl`. Under `guarded`,
  the `keep_low` cap stops this. Tests: `test_liar_model_leaves_arq_and_ayl_scores_unchanged_under_guarded`, and
  `test_liar_model_adds_confident_errors_under_no_arq_ayl`, which proves the difference is real.
- Under `guarded` and `top_two`, an adopted language is always in the code's top-two set. Test:
  `test_top_two_refuses_choice_outside_ranking`, with the tie cases.

**Why `guarded` is the default.** The default is shipped before the guarded real run exists. It must therefore be
safe against the failures already measured, whichever model answers:

- By construction it adds no confident error, and it cannot change an `arq` or `ayl` score. Both failures were
  measured on 2026-11-28.
- It still lets a model break a near-tie between the code's two best candidates. That is where the Tunisian gain
  came from.
- Its remaining risk, an adopted wrong label among the top two, is visible in the comparison and judged by the rule
  below.

**What the audit showed, and why the default does not follow the oracle.** With a perfect model (the oracle fake),
the selection rule picks `keep_low`: 180/180 correct against 163/180 for `guarded`, both with zero confident errors.
That is the rule working as intended, because a model that is always right should be adopted everywhere. It is not
evidence for a real model.

On the only real evidence, `keep_low` fails the rule:

- it adopts exactly the labels `unguarded` adopts, and only lowers confidence;
- the 2026-11-28 run lost `arq` 12 to 10 and `ayl` 2 to 1 under `unguarded`, which breaks condition (b) below.

`guarded` is the most adopting policy that cannot fail (b) on `arq` or `ayl`. So the default stays `guarded`, and the
manual real run applies the rule: if a model earns `keep_low`, or loses to `record_only`, the rule says so.

`record_only` was the main alternative. It is safe, but it throws away the measured Tunisian gain. The selection
rule below picks it automatically whenever `guarded` fails on the real run.

### 3. A selection rule, written down before the real run

`select_adoption_policy(comparison) -> AdoptionPolicy` is a pure function in `evaluation.py`, exposed through the
contract. It is the decision rule, written as code so it is tested and cannot be fitted after the fact. A policy
qualifies when both of these hold:

- (a) its overall `confident_errors` is no more than the code-only count;
- (b) for every variety in `per_variety`, `correct` is no less than the code-only count.

Among the qualifying policies it returns the one with the most `overall.correct`. Ties go to the policy that adopts
less, in this order: `record_only`, `guarded`, `top_two`, `no_arq_ayl`, `keep_low`, `unguarded`. When no consult
returned `used`, it returns `record_only`, because nothing was measured that could justify adopting. `record_only`
always qualifies, since its answers are the code's.

### 4. The budget: a real deadline, and a stated timeout rate

- `DecideRequest` gains `deadline_s: float | None = Field(None, gt=0, le=600)`, the same as `GenerateRequest`. The
  service already honours it (`service.py:470-472`), and the cache key already excludes it (`service.py:493`).
- `call_decide` and `call_generate` pass `deadline_s = budget_s + DEADLINE_GRACE_S`, with
  `DEADLINE_GRACE_S = 0.5` (`to_confirm`).
- **The timeout status is decided by timestamps, not by which wait loses a race.** Inference reports an exhausted
  deadline as `NoModelAvailable` (`modules/inference/service.py:462`), and `_guarded` maps that to `unavailable`
  (`inference_port.py:44`). Two orderings could therefore hide a timeout:
  - the inner deadline fires first;
  - the caller is delayed between submitting and waiting (`inference_port.py:56-62`), and finds a future that has
    already failed.

  `_run` closes both:
  - It records `started = _now()` (`_now = time.monotonic`, a module-level name the tests can replace) just before
    submitting.
  - `_guarded` returns the time its call finished, `finished = _now()`, with the outcome.
  - `_run` waits for at most `max(0, started + budget_s - _now())`.
  - The outcome is `timeout` when the wait expires, or when `finished - started >= budget_s`, whatever the inner
    outcome was. An answer that arrives at or after the budget is discarded, never adopted.
  - Every other outcome keeps its status. `blocked` is decided by the gate before any provider call, and stays
    `blocked` only when it finished inside the budget.
- **Rule 1:** a call whose outcome was not known within `budget_s` of submission is reported `timeout`. It is never
  `unavailable`, and never `used`.
- **Rule 2:** once inference has built its runtime, it stops working on an abandoned call within
  `budget_s + DEADLINE_GRACE_S`. The slot is freed instead of being held for up to 60 s, so a run of timeouts can no
  longer turn into `busy`.

  **Limit:** the deadline starts at `rt.clock()`, which is read after `runtime()` (`service.py:476-478`). So the
  first call in a process, which builds the runtime lazily, can hold its slot for longer than the bound. This is a
  one-time cost per process. Moving the start of the deadline before `runtime()` would change the inference module's
  injectable-clock design, and is left out (see Out of scope).
- Tests (all on a replaced `_now` or the inference fake clock; no wall-time assertion):
  - `test_decide_deadline_caps_the_call` (inference), with a fake clock, following `test_task_limits.py:117`;
  - `test_call_decide_passes_budget_plus_grace_as_deadline` and
    `test_call_generate_passes_budget_plus_grace_as_deadline` (language);
  - `test_failure_finished_after_budget_is_timeout`: the stand-in raises `inference.NoModelAvailable` while `_now`
    reports `finished - started` equal to `budget_s`. This is the late-reading caller.
  - `test_failure_finished_before_budget_stays_unavailable`: the same with `budget_s - 0.001`, the other side of the
    boundary.
  - `test_answer_finished_after_budget_is_timeout_not_used`;
  - `test_slow_call_returns_timeout_within_budget`: the existing test, kept unchanged.
- `DETECT_BUDGET_S` stays at 3.0 s. It bounds the extra delay that a low-confidence utterance adds to a voice turn,
  and voice is the only live caller of the model path (`modules/voice/service.py:210`).
- **Intended timeout rate:** at most 5 % of detection consults, at the 3 s budget, on the manual real-model run.
- The 2026-11-28 run had 12/52 calls over budget, 23 %. The 0.7 s figure does not describe this call:
  - it is a one-word completion, while verbalized decide asks for a JSON distribution of up to 4 options;
  - the guarded HTTP client opens a new connection for each call;
  - the measured mean was about 2.2 s per call.
- If the manual run still shows more than 5 % timeouts once the deadline is in place, the fix belongs to the decide
  call's cost, not to a longer wait: a shorter verbalized answer, or reusing connections. That is a follow-up in the
  inference module (see Out of scope). A timeout is safe by construction, since the code answer is kept at low
  confidence. So an over-target rate costs latency and money, never correctness.

### 5. Measurement: fakes in CI, the real model by hand

- **CI** (`test_policy_comparison.py`) runs `compare_adoption_policies` on all 180 labelled sentences. Each
  `inference.decide` stand-in answers per item, by looking up the item's label from the text:
  - **oracle:** the true language when it is among the offered options, otherwise `options[0]`, with probability
    0.99;
  - **liar:** if the code-only answer is wrong, it agrees with it, which is the agreement path that made confident
    errors. Otherwise it picks the first offered option that is not the true language. Probability 0.99.

  The tests assert the rules above, plus:
  - `unguarded` shows confident errors under the liar. This proves that the measurement can see the failure, so the
    test cannot pass vacuously.
  - `guarded` is at least as accurate as the code alone under the oracle.
  - **No test requires a selection that the rule cannot produce.** Instead, for both fakes:
    - the selected policy qualifies under (a) and (b);
    - no qualifying policy has more `overall.correct`;
    - every qualifying policy tied with it on `overall.correct` comes later in the tie-break order.

    These are checked against the comparison's own reports, not against hard-coded expectations.
  - Two consequences are asserted on their own, because they follow from the specification:
    - under the oracle the selection is not `record_only`. Under `keep_low`, adopting a right answer can only add
      correct answers and never a confident error, and code alone leaves some low-confidence items wrong (152/180,
      `README.md:57-70`), so `keep_low` strictly beats `record_only`;
    - under the liar the selection is not `unguarded`, since it has confident errors, which breaks (a).
  - The selected policy for each fake is pinned in the regression table: the audit measured `keep_low` under the
    oracle. It is a measured value, not a requirement written beforehand.
  - The exact per-policy table for both fakes is pinned as constants, measured once by the implementer, as a
    regression table in the style of `TARGETS_NOT_MET` (`test_accuracy.py:27`).
- **Manual** (`scripts/language_model_check.py`): never collected, never imported by a test.
  - It reads only the repository's two synthetic sentence files. It has no input option, so it cannot send other text
    at level `public`.
  - It runs `compare_adoption_policies(items, level="public")` through the real runtime.
  - **It disables the inference cache** by setting `INFERENCE_CACHE_ENABLED=false` (`cache_enabled`,
    `kernel/config.py:84`, prefix `INFERENCE_` at `:73`) before anything builds the runtime. The cache is on by
    default, and its key ignores `deadline_s` (`service.py:493`). Without this, a second run, or the run at
    `--budget-s 10`, would reuse stored answers, and the latencies and timeout rate would be wrong.
  - It counts answers with `usage.cached == True`. If that count is above 0, it prints the count and exits 3, so a
    contaminated run cannot be recorded.
  - It wraps `modules.inference.contract.decide` to record each call's wall time and outcome.
  - It prints:
    - the per-policy table;
    - the model status counts, with timeouts and busy shown separately;
    - the timeout rate;
    - latency p50 and p95;
    - the policy that `select_adoption_policy` picks.
  - `--budget-s` overrides `DETECT_BUDGET_S` for a run that measures the latency distribution beyond 3 s.
  - `--env-file PATH` loads only the `LUNAROUTE_*` variables from a git-ignored `.env`, and never prints them.
  - `--out PATH` writes a per-call log with item id, offered options, choice, probabilities, status and latency. It
    contains no text.
  - It exits 2 without a key, like `tapra_live_check.py`.
  - **Database prerequisite.** An external call needs the guards digest key and an egress write in PostgreSQL
    (`modules/guards/store.py:269-277`). The key is created by migration
    `modules/guards/migrations/guards_0002_mapping_and_egress.py`. Without it, every call ends `unavailable` before
    reaching LunaRoute.
    - The script takes `DATABASE_URL` from the environment the operator sets. It never loads it from `--env-file`,
      so a run cannot write egress records into another checkout's database by accident.
    - Before any model call, it calls `modules.guards.contract.health()`. Unless the status is `ok`, it prints the
      error type and the hint "DATABASE_URL must point at a database migrated with `python -m kernel.migrations
      upgrade`", and exits 4.
  - **A run that did not measure the model is refused.** After the comparison, if `model_calls` holds any `blocked`
    or `unavailable`, or no `used` at all, the script prints the counts and exits 5. `timeout` and `busy` are
    allowed, because they are part of what is measured. Only a run that exits 0 may be recorded in the README.

## Work units

All paths are relative to `platform/`. Run tests from `platform/` with the venv
`~/.cache/afi-venvs/issue-191-language-model-trust`. No unit installs anything or starts a service. **Never run the
full suite** (the machine is short of memory): run only the files listed per unit.

### U1: inference, an optional deadline on `DecideRequest`

- **Module:** `modules/inference`
- **Depends on:** none
- **Files:** `modules/inference/contract.py`, `modules/inference/tests/test_task_limits.py`,
  `modules/inference/README.md`.
- **Change:**
  - Add `deadline_s: float | None = Field(None, gt=0, le=600)  # optional cap on the whole call, in seconds` to
    `DecideRequest` (`contract.py:129`), the same field as `GenerateRequest` has at `contract.py:123`.
  - Do not change `service.py`: `_task_policy` (`service.py:465-473`) already reads the field through `getattr`, and
    the cache key already excludes it (`service.py:493`). Confirm both by reading them, and say so in the report.
  - Add one sentence to the inference README where `deadline_s` or the budgets are described (near
    `README.md:264`): decide accepts the same optional deadline.
- **Tests** (`test_task_limits.py`, following the pattern at `:110-125`, with a fake clock and no wall time):
  - `test_decide_deadline_caps_the_call`: a decide task whose model fails retryably stops retrying before
    `started_at + deadline_s`, and without a deadline makes the class's full number of attempts.
  - `test_decide_deadline_bounds`: `0` and `601` are refused by validation, and `600` is accepted.
  - `test_decide_deadline_not_in_cache_key`: two otherwise identical decide requests with different deadlines share
    one cache entry. Use the existing cache test pattern if the file has one. Otherwise assert that
    `request.model_dump_json(exclude={"known", "deadline_s"})` is equal for both.
- **Done when:** `pytest modules/inference/tests/test_task_limits.py modules/inference/tests/test_contract.py -q` is
  green, and `lint-imports` passes.

### U2: language, split `detect` and add the adoption policies

- **Module:** `modules/language`
- **Depends on:** none
- **Files:** `modules/language/detection.py`, `modules/language/contract.py`,
  `modules/language/tests/test_detection_model.py`, `modules/language/tests/test_adoption_policies.py` (new).
- **Change:**
  - **`contract.py`:**
    - Add `"not_trusted"` to `ModelStatus`.
    - Add `AdoptionPolicy = Literal["record_only", "unguarded", "keep_low", "top_two", "no_arq_ayl", "guarded"]`.
    - Add `ADOPTION_POLICIES: tuple[AdoptionPolicy, ...]` in the tie-break order: `record_only`, `guarded`,
      `top_two`, `no_arq_ayl`, `keep_low`, `unguarded`.
    - Add a docstring line per policy. Do not touch `evaluate_detection` or the report models (that is U4).
  - **`detection.py`:**
    - Refactor `detect` into the three steps from Approach §2:
      - `_analyse(text)` returns a frozen dataclass `_Analysis` holding `script`, `candidates`, `order`,
        `effective`, `top`, `top_score`, `code_conf`, `cap`, `strong`, `mixed`, `options` and `top_two`, or a final
        `Detection` for the cases that today return before any scoring;
      - `_consult(analysis, text, level)` returns `(decision, status)`;
      - `_settle(analysis, decision, status, policy)` returns a `Detection`.
    - `detect(text, *, level=None, use_model=True)` keeps its signature and its behaviour for code-confident and
      `use_model=False` texts. It calls `_settle(..., DEFAULT_POLICY)`, reading the module global at call time, so a
      test can replace it with `monkeypatch.setattr(detection, "DEFAULT_POLICY", ...)`.
    - Add these constants, each marked `# to_confirm`, with a one-line comment giving the reason (measured
      2026-11-28 on synthetic sentences):
      - `DEFAULT_POLICY: AdoptionPolicy = "guarded"`;
      - `KEEP_LOW_CAP = 0.5`;
      - `UNTRUSTED_DIALECTS = frozenset({"arq", "ayl"})`.
    - Implement `top_two` and the order of checks exactly as defined in the Approach. Keep the `code_conf` reduction
      on disagreement (`detection.py:213-215`) for every policy.
    - Keep `test_malformed_decision_returns_the_code_answer_rejected`: an exception while settling still gives the
      code answer with status `rejected`.
    - Update the module docstring: "strong code evidence is never overturned" stays, and add "a model's answer is
      never confident; it is adopted only among the code's top two candidates, and never into or out of arq or ayl".
- **Tests:**
  - **One test owns the shipped default.** `test_default_policy_is_guarded` is the only test that depends on which
    policy ships. Every other test that exercises adoption names its policy:
    - `test_detection_model.py` gets an autouse fixture that sets `detection.DEFAULT_POLICY` to `"guarded"`, so the
      file describes guarded behaviour whatever ships. This covers its adoption tests, including `:58-64` and
      `test_model_breaks_tie_within_cap` at `:108-114`.
    - `test_adoption_policies.py` calls `_settle` with an explicit policy.

    Switching the default after the real run therefore changes `DEFAULT_POLICY`, that one test, and the README, and
    nothing else.
  - **Update `test_detection_model.py`.** These tests pin today's confident adoption, and must now assert guarded
    behaviour:
    - `test_model_choice_accepted_decided_by_model` (`:58`): confidence `0.5`, `low_confidence`, `decided_by ==
      "model"`;
    - the `agree` half of `test_disagreeing_model_never_yields_a_confident_result` (`:169`): language `fr`,
      confidence `0.5`, `low_confidence`;
    - `test_model_decides_when_code_has_no_evidence` (`:172`): adopted, `low_confidence`.

    Do not weaken any other assertion in that file.
  - **New `test_adoption_policies.py`.** Monkeypatch `inference.decide` the way `test_detection_model.py:19`
    (`_stand_in`) does. Call internal `detection._settle` and `detection._analyse` directly to cover every policy.
    - `test_default_policy_is_guarded`.
    - `test_keep_low_cap_is_below_confident_at`: `KEEP_LOW_CAP < CONFIDENT_AT`.
    - `test_keep_low_never_confident`: under `keep_low` and `guarded`, a probability of 0.99 that agrees with `top`,
      and one with no code evidence, both give `low_confidence` and confidence `<= 0.5`. Under `unguarded`, the same
      inputs are confident, to show the difference is real.
    - `test_top_two_refuses_choice_outside_ranking`: a text with three positive candidates, where the model picks
      the third, gives `not_trusted`, the code answer and `model_choice` set.
    - `test_top_two_includes_second_level_ties`: two candidates tied at the second level are both allowed.
    - `test_top_two_allows_any_option_without_evidence`: `top_score == 0`.
    - `test_top_two_single_positive_candidate_allows_only_top`.
    - `test_no_arq_ayl_refuses_choice_arq` and `test_no_arq_ayl_refuses_when_code_top_is_ayl`.
    - `test_record_only_never_adopts_but_records`.
    - `test_probability_exactly_at_accept_threshold_is_considered`: `0.5` passes check 2, and `0.4999` is
      `rejected`.
    - `test_overruled_takes_precedence_over_not_trusted`: strong evidence plus a choice outside the top two gives
      `overruled`.
    - `test_unguarded_matches_previous_rule`: the three previous assertions (`0.9` confident, and so on) hold under
      `unguarded`.

    Write the input sentences from lexicon cues that exist in `lexicon.py`. Assert the analysis's `top_two` before
    asserting the policy outcome, so the test fails loudly if the sentence does not have the intended shape.
- **Done when:** `pytest modules/language/tests/test_detection_model.py modules/language/tests/test_adoption_policies.py
  modules/language/tests/test_detection.py modules/language/tests/test_accuracy.py modules/language/tests/test_adversarial.py -q`
  is green with no skip, and `lint-imports` passes. `test_accuracy.py` and `test_adversarial.py` must pass unchanged:
  the code path is untouched.

### U3: language, pass the budget as the inference deadline

- **Module:** `modules/language`
- **Depends on:** U1 (`DecideRequest.deadline_s`)
- **Files:** `modules/language/inference_port.py`, `modules/language/tests/test_inference_port.py`.
- **Change:**
  - Add `DEADLINE_GRACE_S = 0.5  # to_confirm`.
  - In `call_decide` (`inference_port.py:72-85`), set `deadline_s=budget_s + DEADLINE_GRACE_S` on `DecideRequest`.
  - In `call_generate` (`inference_port.py:88-`), do the same on `GenerateRequest`.
  - Classify by timestamps, exactly as Approach §4 states:
    - add `_now = time.monotonic`;
    - `_guarded` returns `(result, status, finished)`;
    - `_run` records `started = _now()` just before `_POOL.submit`, and waits `max(0.0, started + budget_s - _now())`;
    - it returns `(None, "timeout")` when the wait expires, or when `finished - started >= budget_s`, whatever the
      inner outcome;
    - otherwise it returns the inner `(result, status)`.

    Keep the `busy` path, which is decided before submission, and the logging (class names only).
  - Keep `DETECT_BUDGET_S = 3.0`, and add a comment beside it: "intended timeout rate at most 5 % of detection
    consults; see README".
  - Update the module docstring (`inference_port.py:11`): inference now also stops an abandoned call, shortly after
    the budget, and frees its slot.
- **Tests** (`test_inference_port.py`, with a monkeypatched `inference.decide` and `inference.generate`; no
  wall-clock assertion):
  - `test_call_decide_passes_budget_plus_grace_as_deadline`;
  - `test_call_generate_passes_budget_plus_grace_as_deadline`;
  - `test_grace_is_positive`: `DEADLINE_GRACE_S > 0`;
  - Replace `port._now` with a scripted clock: it returns `started`, then the values the test chooses. The stand-in
    `decide` returns or raises immediately.
    - `test_failure_finished_after_budget_is_timeout`: it raises `inference.NoModelAvailable`, and `finished -
      started == budget_s`. Expect `(None, "timeout")`.
    - `test_failure_finished_before_budget_stays_unavailable`: the same with `budget_s - 0.001`. Expect
      `"unavailable"`.
    - `test_answer_finished_after_budget_is_timeout_not_used`: it returns a decision, and `finished - started ==
      budget_s`. Expect `(None, "timeout")`.
    - `test_answer_finished_before_budget_is_used`.
    - `test_blocked_finished_before_budget_stays_blocked`.
  - Keep `test_slow_call_returns_timeout_within_budget` and the `busy` test unchanged.
- **Done when:** `pytest modules/language/tests/test_inference_port.py modules/language/tests/test_detection_model.py -q`
  is green.

### U4: language, self-test level, status counts, policy comparison and selection rule

- **Module:** `modules/language`
- **Depends on:** U2 (`_analyse`, `_consult`, `_settle`, `AdoptionPolicy`, `not_trusted`)
- **Files:** `modules/language/evaluation.py`, `modules/language/service.py`, `modules/language/contract.py`,
  `modules/language/tests/test_accuracy.py`, `modules/language/tests/test_policy_selection.py` (new).
- **Change:**
  - **`contract.py`:**
    - `DetectionReport` gains `policy: AdoptionPolicy | None = None` and
      `model_status_counts: dict[str, int] = Field(default_factory=dict)`.
    - New model `PolicyComparison(kind="self_test", level: DataLevel | None, model_calls: dict[str, int],
      code_only: DetectionReport, reports: dict[str, DetectionReport])`. `model_calls` holds one status per item
      that needed a consult. `reports` has one entry per `ADOPTION_POLICIES` member.
    - `evaluate_detection(items, *, use_model=False, level: DataLevel | None = None) -> DetectionReport`.
    - `compare_adoption_policies(items, *, level: DataLevel | None = None) -> PolicyComparison`.
    - `select_adoption_policy(comparison: PolicyComparison) -> AdoptionPolicy`.

    Each gets a docstring that says the level is the level of the items, and that only synthetic or public text may
    be labelled `public`.
  - **`service.py`:** the three delegations.
  - **`evaluation.py`:**
    - Validate `level`: `None` or a `DataLevel` member, otherwise `ValueError`.
    - `evaluate_detection` forwards `level` and counts `result.model_status`. It sets `policy` to the default when
      `use_model`, and `None` otherwise.
    - `compare_adoption_policies` makes one `_analyse` and at most one `_consult` per item, then calls `_settle`
      for each policy, and builds one report per policy plus the code-only report. Code-only means `_settle` with
      status `not_allowed`, the same as `use_model=False`.
    - `select_adoption_policy` implements Approach §3 exactly.
    - Factor the per-item scoring that already exists (`evaluation.py:14-31`) so all three functions share it.
- **Tests:**
  - **`test_accuracy.py`:**
    - Add `test_evaluate_detection_forwards_level`: a stand-in `decide` records `request.messages[1].level`. With
      `level="public"` every recorded level is `"public"`; by default every recorded level is `None`.
    - Add `test_evaluate_detection_rejects_unknown_level`.
    - Add an assertion to `test_reverse_cases_with_wrong_model` (`:120`) that `report.model_status_counts` is
      non-empty and contains no `blocked`.
    - Change no existing target constant.
  - **New `test_policy_selection.py`:**
    - `test_each_item_consults_the_model_once`: a counting stand-in `decide` is called once per low-confidence item,
      not once per policy.
    - `test_comparison_reports_every_policy_and_code_only`.
    - `test_empty_item_list`: reports with `n = 0`, and `record_only` selected.
    - Unit tests of `select_adoption_policy` on hand-built `PolicyComparison` objects (built from `VarietyScore`
      values, with no model):
      - confident errors equal to code-only qualify, and one more is excluded;
      - a variety's `correct` equal to code-only qualifies, and one less is excluded;
      - ties go by the listed order;
      - no `used` consult returns `record_only`;
      - `record_only` is returned when nothing else qualifies;
      - a policy that is better overall but loses one item in a single variety is not chosen.
- **Done when:** `pytest modules/language/tests/test_policy_selection.py modules/language/tests/test_accuracy.py
  modules/language/tests/test_adoption_policies.py -q` is green with no skip, and `lint-imports` passes.

### U6: language, whole-set measurement with fakes, and the real-gate wiring tests

- **Module:** `modules/language` (tests only)
- **Depends on:** U4 (`evaluate_detection(level=...)`, `compare_adoption_policies`, `select_adoption_policy`,
  `model_status_counts`)
- **Files:** `modules/language/tests/test_policy_comparison.py` (new), `modules/language/tests/test_inference_wiring.py`.
- **Change:** tests only. No production file may change. If a test shows a production defect, stop and report it.
- **Tests:**
  - **`test_inference_wiring.py`**, using the existing subprocess harness `_run(..., script=...)` at `:96`. Add a
    script variant that calls `c.evaluate_detection([...two low-confidence items...], use_model=True,
    level=LEVEL)` and prints `model_status_counts`.
    - `test_unlabelled_level_is_blocked_and_counted`: model `fake.int` (clearance internal), level `None`, gives
      `{"blocked": 2}`.
    - `test_public_level_reaches_the_model`: same model, level `"public"`, gives no `blocked`, and every status is
      one of `used`, `rejected`, `overruled` or `not_trusted`.

    Keep the file's pinned-settings checks.
  - **New `test_policy_comparison.py`.** It uses the oracle and liar stand-ins described in Approach §5, built per
    item from `tests/data/labelled_sentences.jsonl`, read the way `test_accuracy.py` reads it.
    - `test_liar_model_adds_no_confident_error_under_guarded`: also covers `keep_low`.
    - `test_liar_model_shows_confident_errors_under_unguarded`: more than 0.
    - `test_liar_model_cannot_change_arq_or_ayl_correct_counts`: under `guarded` and `no_arq_ayl`, `correct` for
      `arq` and `ayl` equals code-only.
    - `test_liar_model_leaves_arq_and_ayl_scores_unchanged_under_guarded`: the full `VarietyScore`, including
      `confident_errors`.
    - `test_liar_model_adds_confident_errors_under_no_arq_ayl`: `arq` plus `ayl` confident errors are above
      code-only. This shows why `guarded` needs `keep_low`.
    - `test_oracle_guarded_not_below_code_only`.
    - `test_selection_is_consistent_with_the_rule`, for both fakes: the selected policy qualifies, no qualifying
      policy has more `overall.correct`, and every qualifying policy tied with it comes later in the tie-break
      order.
    - `test_oracle_selection_is_not_record_only` and `test_liar_selection_is_not_unguarded`.
    - `test_pinned_tables`: the exact per-policy `(correct, confident_errors)` for `aeb`, `arq`, `ayl` and overall,
      plus the selected policy, under both fakes. These are constants measured once. The audit's probe measured, for
      the oracle, `keep_low` 180/180, `guarded` 163/180, and the selection `keep_low`. If the implementer measures
      something else, report it rather than adjusting it away.
- **Done when:** `pytest modules/language/tests/test_policy_comparison.py modules/language/tests/test_inference_wiring.py -q`
  is green with no skip.

### U5: manual real-model script and README

- **Module:** `scripts/`, `modules/language` (docs only)
- **Depends on:** U3, U4, U6 (the pinned fake tables are copied into the README)
- **Files:** `scripts/language_model_check.py` (new), `modules/language/README.md`.
- **Change:**
  - **The script**, modelled on `scripts/tapra_live_check.py`:
    - Its docstring reads "Contrôle réel manuel; jamais collecté par pytest, jamais importé par un test".
    - It has no input option. It reads `modules/language/tests/data/labelled_sentences.jsonl`, or, with
      `--set adversarial`, `adversarial_sentences.jsonl`.
    - `--env-file PATH` loads only the keys starting with `LUNAROUTE_` into `os.environ`.
    - `--budget-s` sets `modules.language.inference_port.DETECT_BUDGET_S`.
    - `--out PATH` is optional and writes a JSONL per-call log with no sentence text.
    - It exits 2 when `LUNAROUTE_API_KEY` is empty.
    - It sets `os.environ["INFERENCE_CACHE_ENABLED"] = "false"` before importing anything that builds the inference
      runtime.
    - It counts answers with `usage.cached`, and exits 3 when that count is above 0.
    - It reads `DATABASE_URL` from the environment only. Before the run, it calls `modules.guards.contract.health()`,
      and exits 4 with the migration hint unless the status is `ok`.
    - After the comparison, it exits 5 when `model_calls` has any `blocked` or `unavailable`, or no `used`.
    - Exit codes: 0 means recordable; 2 no key; 3 cached answer; 4 guards not ready; 5 the model was not measured.
    - It wraps `modules.inference.contract.decide` to time each call (`time.perf_counter`), and keeps the outcome and
      `usage.latency_ms`.
    - It calls `compare_adoption_policies(items, level="public")` and `select_adoption_policy`.
    - It prints the per-policy table (per variety for `aeb`, `arq` and `ayl`, plus overall), `model_calls`, the
      timeout rate against 5 %, latency p50 and p95 (`statistics.quantiles`), and the selected policy.
    - It never prints a key, a sentence or a model's raw text. It imports only `modules.language.contract`,
      `modules.inference.contract`, `modules.guards.contract`, `modules.language.inference_port` (for the budget override, which is acceptable
      in a manual script outside the import contracts), and the standard library.
  - **The README** (French):
    - Update `README.md:16` for the new signature, and add the two new contract functions to the table.
    - Rewrite the model rule at `README.md:27-29`: a model's answer is never confident; it is adopted only among the
      code's two best candidates, never into or out of `arq` or `ayl`; and these constants are `to_confirm`.
    - Add a section "Politiques d'adoption du modèle" with:
      - the policy table;
      - the selection rule;
      - the 2026-11-28 real-model figures for `unguarded`, the only policy that existed then;
      - the pinned fake tables from U6, with one sentence explaining that the oracle selects `keep_low` because a
        perfect model should be adopted everywhere, and why the default is nonetheless `guarded`;
      - a row "guarded, vrai modèle: à mesurer (commande ci-dessous)" with the exact command.
    - Update `README.md:47` (budgets): the budget is now also the inference deadline. The intended timeout rate is at
      most 5 %, against 12/52 measured on 2026-11-28 before the deadline existed. Explain why 0.7 s does not describe
      a decide call.
    - Replace "Un essai avec un vrai modèle" (`README.md:130`) with the manual command.
    - Note that native-speaker review of the dialect sentences is still pending.
- **Tests:** none collected (manual script, same as `tapra_live_check.py`). Check it with
  `python -m py_compile scripts/language_model_check.py`, then `python scripts/language_model_check.py` with no key:
  it must exit 2 and print nothing secret. With a dummy key and `DATABASE_URL` pointing at an unreachable address, it
  must exit 4 without any provider call.
- **Done when:** both commands behave as stated, and `lint-imports` passes.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1, U2 | No dependency. U1 is in `modules/inference`, U2 in `modules/language` (`detection.py`, `contract.py`, two test files): no shared file. |
| 2 | U3, U4 | U3 needs U1's field, and U4 needs U2's split and types. U3 touches `inference_port.py` and `test_inference_port.py`; U4 touches `evaluation.py`, `service.py`, `contract.py`, `test_accuracy.py` and `test_policy_selection.py`: no shared file. |
| 3 | U6 | Needs U4's functions. It touches two test files only. |
| 4 | U5 | Needs U3's deadline, U4's functions and U6's pinned tables. |

## Test strategy

- **Spec, tests and code.** Each rule in the Approach is stated in one sentence and has a named test that fails under
  today's code:
  - `test_keep_low_never_confident` fails today on the agreement path.
  - `test_liar_model_adds_no_confident_error_under_guarded` fails under `unguarded`, as its companion test shows.
  - `test_unlabelled_level_is_blocked_and_counted` fails today, because the report has no counts.
  - `test_evaluate_detection_forwards_level` fails today, because there is no parameter.
  - `test_call_decide_passes_budget_plus_grace_as_deadline` fails today, because there is no field.
  - `test_failure_finished_after_budget_is_timeout` fails today, because a late `NoModelAvailable` is reported
    `unavailable`.
- **Fakes, not the network.** Every collected test uses either a monkeypatched `inference.decide` or the fake
  provider in a subprocess. No test reads `.env` or opens a socket to LunaRoute.
- **The real model** is measured only by `scripts/language_model_check.py`, which is not collected.
- **Skips.** CI forbids skips (`kernel/pytest_skip_gate.py`). No new test needs AFI data, so none is marked
  `afi_data`, and none may skip.
- **Shards.** CI runs four shards. The new files are distributed by `scripts/shard_tests.py` with no edit. Do not
  touch `.github/workflows`.
- **Timing.** No new test asserts wall time. Deadline behaviour is tested on a fake clock (U1), or by inspecting the
  request (U3). `timing.py` is not used.
- **Local runs.** Per-unit files only, as listed in each unit. The dispatching session runs the gates.

## Edge cases

- **No code evidence** (`top_score == 0`): `top_two` allows any offered option, and `keep_low` keeps the result low.
  `test_top_two_allows_any_option_without_evidence`, `test_keep_low_never_confident`.
- **A tie between two dialects:** `top` becomes the standard language (`detection.py:162-167`), and both dialects
  are allowed. `test_top_two_includes_second_level_ties`.
- **Only one candidate scored:** the options are the whole script list, but only `top` is in the top two, so a
  different choice is `not_trusted`. `test_top_two_single_positive_candidate_allows_only_top`.
- **A probability exactly at 0.5** passes the acceptance check, and 0.4999 is rejected.
- **Strong evidence and an untrusted choice:** `overruled` wins.
- **Latin script:** `arq` and `ayl` are never candidates, so `no_arq_ayl` only affects Arabic-script text.
- **`level="personal"`:** every consult is `blocked`, every policy equals code-only, and the rule returns
  `record_only`.
- **Every consult times out or is unavailable:** the same, and the counts show it.
- **Empty or emoji-only text:** `_analyse` returns the final `Detection`, with no consult and the same result in
  every policy.
- **`compare_adoption_policies` on an empty list:** reports with `n = 0` (the existing `_score` handles `n = 0`),
  empty counts, and `record_only` selected.
- **An abandoned call:** the language module reports `timeout` at `budget_s`. Inference stops at
  `budget_s + DEADLINE_GRACE_S`, plus the time it takes to record the attempt.
- **Inference gives up after the budget has expired:** the status stays `timeout`, never `unavailable`.
- **A cached answer in a manual run:** the cache is disabled, and the script refuses a run that still reports a
  cached answer (exit 3).

## Project rules

- **Numbers from code.** Confidence, the low-confidence flag, the top-two set and the selected policy are computed by
  code. A model contributes only a label and an uncalibrated probability, and that probability can no longer make an
  answer confident. The selection rule is a tested function, not a judgement made after reading the results.
- **Humans decide.** Not touched: nothing is awarded, approved, signed, notified or paid.
- **Data protection.**
  - Every model call still goes through `inference.decide` with task `language.detect`.
  - The new `level` parameter only forwards what the caller states, and the default (`None`, confidential) is
    unchanged.
  - The manual script hard-codes the two synthetic, public sentence files, so the `public` label is true. It has no
    input option.
  - No AFI data appears in tests, fixtures, the README or this plan. The per-call log holds ids and labels, no text.
  - The key is read only from a git-ignored `.env` or the environment, and is never printed.
- **Citations.** Not touched.
- **Languages.** Code in English. The README in French. No user-facing screen text changes.
- **Module boundaries.** Language tests import only `modules.inference.contract`. The new contract functions sit in
  `modules/language/contract.py`. `lint-imports` is run in every unit.

## Interaction surface

- **`detect` callers:**
  - `modules/voice/service.py:210` is the only production caller with the model on. It uses `level` and the default
    `use_model=True`, and reads `.language` only. Under `guarded` it will receive fewer model-switched labels, and no
    other change.
  - `modules/dalila_conversation/service.py:39`, `modules/proc_assistant/languages.py:33` and
    `modules/proc_legal_assistant/languages.py:12` all pass `use_model=False`. They read `low_confidence`
    (`proc_assistant/languages.py:37`, `proc_legal_assistant/languages.py:16`) on the code path, which is unchanged.
- **`Detection` constructed by other modules' tests:**
  - `modules/voice/tests/fakes.py:151,153`;
  - `modules/proc_assistant/tests/test_languages.py:53,75`;
  - `modules/proc_legal_assistant/tests/test_languages_arabizi.py:24`;
  - `modules/proc_legal_assistant/tests/test_service_english.py:163`.

  They use existing `ModelStatus` values. Adding `not_trusted` keeps them valid.
- **`evaluate_detection` and `DetectionReport`:** no caller outside the language module (scout). `app/evaluation`
  does not call it (`app/evaluation/adapters.py:40` uses its own `SelfTestAdapter`). The new report fields have
  defaults.
- **`DecideRequest`:** other builders are `modules/agent/graph.py:161,198` and `modules/dalila_semantic/decision.py:54`.
  The new field is optional with default `None`, so their behaviour does not change.
- **The inference registry:** not changed. `language.detect` stays `live` on `lunaroute.chat` with an `ollama.chat`
  fallback.
- **Schema, roles, events, screens:** none. No table, route, event or screen is touched (checked: the language module
  has `migrations/` but this change adds no storage).

## Risks and open questions

- **No BLOCKING question.**
- Non-blocking: on a perfect model the rule prefers `keep_low` over `guarded` (audit probe: 180/180 against
  163/180). The default does not follow the oracle, because `keep_low` adopts the very labels that lost `arq` and
  `ayl` accuracy on the 2026-11-28 real run. The real run decides through the rule.
- Non-blocking: **the real-model confirmation of `guarded`** is a manual step (Verification 3) that needs the
  LunaRoute key, which only the dispatching session's machine holds. If `select_adoption_policy` picks a policy other
  than `guarded` on that run, the dispatching session changes `DEFAULT_POLICY` and `test_default_policy_is_guarded`
  in the same branch, and records the table in the README. Those are the only edits needed: every other adoption
  test names its policy (U2). If the run cannot be made before merge, `guarded` ships:
  it is safe by construction against both measured failures. The README's "à mesurer" row then stays, and a
  follow-up issue tracks it.
- Non-blocking: `UNTRUSTED_DIALECTS = {arq, ayl}` rests on 14 synthetic sentences per variety, measured once. It is
  marked `to_confirm`. Lifting it needs a native-speaker-reviewed set and a run in which `select_adoption_policy`
  picks a policy without the exclusion.
- Non-blocking: verbalized probabilities are not calibrated. That is the reason `keep_low` exists, and why
  `MODEL_ACCEPT_AT` remains a weak filter.
- Open blocker issues: none. #9, #98, #189 and #193 are merged.

## Verification

1. **Gates**, from `platform/`, run by the dispatching session: `lint-imports`, then the language and inference test
   directories (`pytest modules/language modules/inference -rs -q`), not the full suite.
2. **The silent failure is gone.** `test_unlabelled_level_is_blocked_and_counted` shows `blocked` counts for an
   unlabelled run, and `test_public_level_reaches_the_model` shows the model being reached.
3. **Manual real-model run** (the session holding the key, before merge if possible):

   ```bash
   cd platform
   export DATABASE_URL=<a migrated database, e.g. the worktree's afi_issue191>
   python -m kernel.migrations upgrade
   python scripts/language_model_check.py --env-file <main checkout>/.env --out /tmp/lang-run.jsonl
   ```

   Record in the README:
   - the per-policy table;
   - the timeout rate against 5 %;
   - p50 and p95;
   - the selected policy.

   Repeat once with `--budget-s 10`, to see how far p95 sits beyond 3 s. The script disables the inference cache
   itself, so the second run makes fresh provider calls. If it exits 3, a cached answer got through, and the run
   must not be recorded.
4. **Regression signals after merge:**
   - any confident error on a plain dialect item in `test_accuracy.py`;
   - a change in the pinned fake tables;
   - a real run where `busy` is greater than 0 in sequential use, which would mean the deadline is not reaching
     inference.

## Out of scope

- Reducing decide latency: a shorter verbalized answer format, or connection reuse in the guarded HTTP client. This
  is a follow-up in `modules/inference`, needed if the manual run shows timeouts above 5 %.
- Starting the inference deadline before the lazy `runtime()` build (`service.py:476-478`). The first call in a
  process can hold its slot beyond `budget_s + DEADLINE_GRACE_S`, a one-time cost. Changing this touches the
  inference module's injectable clock, so it is a follow-up.
- Committing a real-model decision log as a replay fixture, and pinning the real-model table in CI. This is a
  follow-up once a log exists.
- Changing the code-path lexicon to improve `ayl` (2/14) and `aeb` (7/14). The targets and floors in
  `test_accuracy.py` are unchanged.
- Native-speaker review of the dialect sentences, which is still pending.
- Wiring `evaluate_detection` into `python -m app.evaluation` (`README.md:129`).

## Design review

Round 1, Codex `gpt-6.1-sol` at effort `max`.

- **Audit verdict:** DO NOT IMPLEMENT.
- **Red team verdict:** SOUND WITH FIXES.

### Raised and fixed

**1. The oracle selection test contradicted the selection rule.** Audit blocker; red team major.

- *What was wrong:* the plan required `select_adoption_policy` to pick `guarded` under the oracle. A replay over the
  current detector gives `keep_low` 180/180 against `guarded` 163/180, both with no confident error, so the rule picks
  `keep_low`.
- *Now:*
  - No test hard-codes a selection the rule cannot produce. `test_selection_is_consistent_with_the_rule` checks the
    selected policy against the comparison's own reports.
  - The only fixed claims are the two that follow from the specification: the oracle does not select `record_only`,
    and the liar does not select `unguarded`.
  - The measured selection is pinned in the regression table.
- *The default was revisited and kept at `guarded`* (Approach §2). On the only real evidence, `keep_low` adopts the
  same labels that cost `arq` and `ayl` accuracy, so it fails condition (b). The oracle shows only that the rule
  rewards a perfect model, which is what the rule should do.

**2. "No `arq`/`ayl` change" was false for `no_arq_ayl`.** Audit major; red team major.

- *What was wrong:* the evaluation groups by the true label. A dialect sentence that the code wrongly labels with a
  non-excluded language can be adopted on model agreement, and so becomes a confident error. The probe found 1 `arq`
  and 11 `ayl` confident errors.
- *Now:*
  - The rule is split. `correct` is unchanged under `no_arq_ayl` and `guarded`. The full `VarietyScore`, including
    confident errors, is unchanged only under `guarded`.
  - Each half has its own test, plus a test showing that `no_arq_ayl` alone does add confident errors.

**3. An exhausted deadline could be counted as `unavailable`.** Audit major; red team major.

- *What was wrong:* the inner deadline raises `NoModelAvailable`, which `_guarded` maps to `unavailable`. If it fired
  first, the timeout rate would be undercounted.
- *Now:*
  - The inference deadline is `budget_s + DEADLINE_GRACE_S` (0.5 s). The language module's wait always expires first
    and is the only source of `timeout`.
  - Rule 1 and Rule 2 are stated in Approach §4.
  - New test: `test_slow_call_then_no_model_available_is_timeout`.

**4. Manual runs could reuse cached answers.** Audit major; red team major.

- *What was wrong:* the cache is on by default and its key ignores `deadline_s`, so the run at `--budget-s 10` would
  reuse the earlier answers.
- *Now:* the script sets `INFERENCE_CACHE_ENABLED=false` before the runtime is built, counts `usage.cached`, and
  exits 3 if any answer is cached.

**5. U4 touched six files.** Audit minor.

- *Now:* it is split.
  - U4 holds the production code, `test_accuracy.py` and the new `test_policy_selection.py`, which has the rule's
    unit tests on hand-built comparisons.
  - The new U6 is tests only: the whole-set fakes and the real-gate wiring.
  - The waves are now U1+U2, then U3+U4, then U6, then U5.

### Raised and rejected

None.

### Could not be checked

- Real LunaRoute accuracy and latency: no live call was made. That is Verification step 3.
- The code, tests and script themselves, which do not exist yet.
- Native-speaker correctness of the dialect sentences.

Round 2 (final), Codex `gpt-6.1-sol` at effort `max`.

- **Audit verdict:** SOUND WITH FIXES.
- **Red team verdict:** SOUND WITH FIXES.

### Round 2: raised and fixed

**1. Rule 2 ignored the runtime setup.** Audit major.

- *What was wrong:* `_serve` reads `rt.clock()` only after `runtime()` (`service.py:476-478`). The first call, which
  builds the runtime lazily, can therefore run past `budget_s + DEADLINE_GRACE_S`.
- *Now:* Rule 2 is stated for a built runtime, and the first-call limit is written down. Moving the start of the
  deadline into inference is listed under Out of scope, with the reason. `timeout` classification does not depend
  on this, because of fix 2.

**2. The grace period did not close the timeout race.** Red team major.

- *What was wrong:* a caller delayed between submitting and waiting can find a future that already failed with
  `NoModelAvailable`, and report it `unavailable`.
- *Now:* `_run` classifies by timestamps.
  - It records `started` before submitting, and `_guarded` returns `finished`.
  - The outcome is `timeout` whenever the wait expires, or `finished - started >= budget_s`. A late answer is
    discarded, never adopted.
  - Boundary tests on a replaced `_now`, on both sides of `budget_s`, cover failures, answers and `blocked`.

**3. Switching the default after the real run left conflicting tests.** Audit major.

- *What was wrong:* the adoption tests in `test_detection_model.py` (`:58-64`, `:108-114`) would fail if the default
  became `record_only`.
- *Now:* `detect` reads `DEFAULT_POLICY` at call time. `test_detection_model.py` pins `"guarded"` with an autouse
  fixture, and `test_default_policy_is_guarded` is the only test of the shipped default. The contingency edit is
  that one constant, that one test, and the README.

**4. The manual run had an undeclared database prerequisite.** Red team major.

- *What was wrong:* external calls need the guards digest key and an egress write in PostgreSQL
  (`modules/guards/store.py:269-277`). On an unmigrated database every call ends `unavailable`, and no rule refused
  such a run.
- *Now:*
  - The prerequisite and the migration command are stated, and the script reads `DATABASE_URL` from the
    environment only.
  - It checks `guards.contract.health()` first, and exits 4 unless the status is `ok`.
  - It refuses to report a run with any `blocked` or `unavailable`, or with no `used` (exit 5).

### Round 2: raised and rejected

None.

### Round 2: could not be checked

Unchanged from round 1: live LunaRoute accuracy and latency, the unbuilt code, and native-speaker review.
