# Opening checklist and opening minutes as drafts of the trust gate

- **Issue:** #50 (residual scope, per the scope ruling in the issue's last comment)
- **Status:** Draft
- **Kind / product:** features · rassed
- **Modules touched:** `platform/modules/proc_drafts`, `platform/app/access.py` (two policy lines),
  `platform/app/tests/test_api_drafts.py`, `platform/app/tests/test_access.py` (two matrix
  entries and the pinned count), `README.md` (route table and trust-gate prose)
- **Plan item:** R1-10 (`docs/PLAN.md:157`)
- **Base:** `origin/main` at `dff4645`
- **Date:** 2026-11-28
- **Size:** small. It fits in one head, so there was no scout and only two explorers.
  The work is three units in two waves.

## Context

Issue #50 asks for a trust gate. It is a queue of drafts that a qualified person validates, edits
or discards, and every document is filled by code. The gate is on `main` already (PR #112). It has
two draft kinds, `reminder_letter` and `penalty_letter`. The issue's "Done when" is met there. The
scope ruling on the issue limits this run to what the scope names and `main` lacks:

- the **opening checklist**, the list the commission checks at the offer-opening session;
- the **minutes** (procès-verbal) of that session.

Both are Word documents. Each becomes a new draft kind and goes through the existing gate.

The binding rules from the ruling are these:

- Code fills both documents. There is no model call.
- Every fact comes from what other modules already hold.
- A fact that nobody holds is shown as a visible blank, to be filled in by hand.
- The minutes record what happened. They propose no award and no elimination.
- Both documents are marked « projet à valider » and follow the same edit rule as the existing
  kinds.
- Audit entries carry no wording and no names.
- There is no screen in this run, because the web console is #113.

Rassed holds very little about an opening session. From exploration, it holds the tender number,
its reference, object and procedure nature, its lots, and the opening date of each lot, with its
time of day when AFI's sheet had one. It also
holds three catalogue rules about the session, two of which are still `to_confirm`. It holds no
commission members, no offers received, no bidders and no required documents. The documents are
therefore mostly structured blanks, and that is the point. The value is a correct frame,
pre-filled with the facts Rassed holds, with every gap shown rather than guessed.

The repository is public. This plan describes data by its shape only.

## Current state

The gate is generic in its store, its edit, validate and discard logic, and its audit. The kinds
are hard-coded in a few parallel places.

- `platform/modules/proc_drafts/contract.py:26` defines
  `DraftKind = Literal["reminder_letter", "penalty_letter"]`, and `:30` defines `DRAFT_KINDS`.
- `contract.py:37` defines `EDITABLE_FIELDS` (the wording a person may change, per kind). `:42`
  defines `REQUIRED_FIELDS` (the computed facts code must supply, per kind). A test asserts that
  the two sets do not overlap: `tests/test_service.py:89`, which loops over `EDITABLE_FIELDS`.
- `contract.py:23` defines `DRAFT_LABEL = "projet à valider"`. `:33` and `:34` define
  `EDITOR_ROLES` and `VALIDATOR_ROLES`.
- `contract.py:107` defines `create_draft(kind, target, title, fields, *, created_by, calculation, now)`.
  It is generic and keeps one pending draft per `(kind, target)`.
- `service.py:98`: `_check_fields` refuses a missing REQUIRED key, checking key presence only, so
  a `None` value passes. It refuses an editable value that is not a string of 2000 characters or
  fewer.
- `service.py:150` is the edit rule. It refuses any key outside `EDITABLE_FIELDS[kind]`:
  `refused = set(changes) - EDITABLE_FIELDS[draft.kind]`. This is the only mechanism. "Dates,
  numbers and amounts may not change" holds because facts are not editable keys.
- `service.py:78` is `_audit`. It copies no wording field and no note. It does copy
  `draft.calculation.inputs` and `draft.calculation.output` verbatim, so those must hold no
  names and no wording.
- `service.py:215` is `reminder_from_alert`. It is the in-module pattern for a per-kind builder.
  It lazily imports `modules.proc_contracts.contract` at `:216`, builds the fields, and calls
  `create_draft` with target `alert:<id>`.
- `documents.py:118` is `build_docx`. It uses python-docx and pins the core properties. It does
  **not** give identical bytes: `documents.py:130` saves the ZIP members with the current
  timestamps, so two renders under different clocks differ in bytes while their extracted content
  is identical (both audit runs confirmed this in memory). It writes `_header`, then `_banner` at
  the top, then the per-kind body, then `_banner` again at the bottom.
  - The dispatch dict at `documents.py:127` is
    `{"reminder_letter": _reminder, "penalty_letter": _penalty}[draft.kind]`. A new kind that is
    not in it raises `KeyError`.
  - `documents.py:20` defines
    `BANNER_PENDING = "PROJET À VALIDER — ne pas envoyer"`.
  - `docx_text(bytes)` reads back the header, paragraph and table text for tests.
  - Existing documents are French only. There is no Arabic and no RTL handling anywhere in
    proc_drafts.
- `migrations/proc_drafts_0002_drafts.py:54` pins the kinds with a CHECK, not an enum:
  `sa.CheckConstraint("kind IN ('reminder_letter', 'penalty_letter')", name="ck_drafts_kind")`.
  The same constraint is declared in `adapters/sql.py:37`. 0002 is applied, so a new
  `proc_drafts_0003` is required.
  - Migrations are discovered by folder (`kernel/migrations/__init__.py:40`).
  - `kernel/tests/test_migrations_all.py:41` lists tables only, so it needs no edit.
- `tests/test_store_sql.py:30-52` holds the drift guard. It compares columns, types, nullability,
  primary keys and indexes, but not CHECK constraints.
- `adapters/http.py`:
  - The read, get, document, edit, validate and discard routes accept any kind. The `kind` query
    filter is typed `DraftKind`, at `:52`.
  - Creation is per source. `:76` is `POST /drafts/reminders`, which takes `ReminderIn` at `:25`
    and returns status 201.
  - The actor comes from `request.state.user` (`:38`), never from the body.
  - `_errors` (`:45`) maps `DraftNotFound` to 404 and `DraftRejected` to 409.
- `platform/app/access.py:60-71` is the `POLICY` table. Any route not listed is denied
  (`enforce_access`, `:97`). Lines `:63` and `:71` give the creation routes `DRAFT_EDITORS`.
  `app/tests/test_api_drafts.py:102-105` asserts that the access role sets equal the contract
  role sets.
- `platform/app/api.py:19,48-49` already mounts the drafts router. It needs no edit.
- `platform/modules/proc_contracts/contract.py:108` is `get_tender(n: int) -> list[TenderLot]`. It
  returns all lots of a tender, or an empty list if the tender is unknown. It is sync and needs no
  session. `TenderLot` is defined at `:27-69`. The fields used here are:
  - `n: int` and `id: str`;
  - `lot: str | None`, the lot label;
  - `reference: str | None` and `object: str | None`;
  - `nature: str | None`, which is `"ordinary" | "simplified" | "framework"` from
    `proc_importers/adapters/tracking_xlsx.py:31`;
  - `opening: datetime | None` (`:39`).

  `TenderLot` also holds post-award facts that the opening documents must never read:
  `awardee`, `amount_tnd`, `commission_opinion`, `board_*` and `signature_date`.
- `platform/modules/proc_rules/service.py:236` is `deadline_for(rule_id, trigger, ...) -> RuleResult`.
  It is exported by `proc_rules/contract.py`.
  - It returns `value` (a date, or `None` with the flag `no_uniform_period` when `days: null`),
    plus `kind`, `status`, `source` and `flags`.
  - It handles negative days.
  - The catalogue is `data/rassed/rules/rules_draft.yaml` (tracked). Three of its rules concern the
    opening session:

| id | kind | source | status | days |
| --- | --- | --- | --- | --- |
| `opening_commission_invitation` (yaml:44-51) | legal | "Art. 58" | to_confirm | -3 calendar |
| `simplified_commission_invitation` (yaml:24-31) | legal | "Art. 51" | to_confirm | -3 working |
| `missing_documents_period` (yaml:52-57) | legal | "Art. 60" | active | null |

  No catalogue rule carries a decree version. The article appears only inside `source`.

**What does not exist.** Exploration found none of the following, in any module:

- Opening commission members, composition, quorum, chair or attendance.
  - `proc_contracts.commission_number` and `commission_opinion` belong to the control commission,
    after evaluation.
  - The `proc_or` scheduler covers control commission and board sessions only.
- Number of offers received, the bidder list, and per-bidder amounts.
- Required documents, guarantees ("caution provisoire"), the buyer, a publication date, and the
  place of the session.
- The opening **time** is held in some cases, not all.
  `proc_importers/adapters/tracking_xlsx.py:37-38` parses `DD/MM/YYYY HH:MM` and keeps the hours
  and minutes, so `TenderLot.opening` carries a time of day when AFI's sheet had one. A date-only
  cell becomes midnight, and that is indistinguishable from "no time held". The stored datetime is
  naive, in AFI's local time. No module holds a time zone setting, and nothing in `platform/`
  uses `zoneinfo`.
- Any catalogue rule on quorum, required documents or guarantees.
- A decree version for any rule.
- Any record of what happened during an opening. The `opening` life-cycle event stores only a
  date.
- Any opening checklist or minutes code. A grep for `opening_checklist`, `minutes`, `procès-verbal`
  and `checklist` finds nothing relevant.
- Arabic in any draft document.
- A generic `POST /drafts` creation route.
- A test that compares the `ck_drafts_kind` CHECK constraint with `DRAFT_KINDS`.
- No `NotImplementedError` stub sits on this path. `proc_legal` is a stub, but it is not needed.

## Approach

Add two draft kinds to `proc_drafts`, built the same way as the reminder: a builder inside the
module reads other modules' contracts and calls the generic `create_draft`.

- **`opening_checklist`** has target `tender:<n>` and title `Liste de contrôle d'ouverture des
  plis — AO <n>`.
- **`opening_minutes`** has target `tender:<n>` and title `Procès-verbal d'ouverture des plis —
  AO <n>`.

New contract functions, next to `reminder_from_alert`:

```python
def opening_checklist_from_tender(tender_n: int, *, created_by: str = "system",
                                  now: datetime | None = None) -> Draft: ...
def opening_minutes_from_tender(tender_n: int, *, created_by: str = "system",
                                now: datetime | None = None) -> Draft: ...
```

**Facts.** A builder reads only `get_tender(n)` from `proc_contracts.contract` and only
`deadline_for` from `proc_rules.contract`. Both are lazy imports inside the function, as at
`service.py:216`. From each `TenderLot` it reads only an allow-list of fields:

- `n` and `id`;
- `lot`;
- `reference` and `object`;
- `nature`;
- `opening`.

Both kinds share these fields. Every key is always present, and `None` means "not held":

- `tender_n: int`.
- `tender_label`: `"AO <n>"`.
- `reference`: str or None, taken from the first lot.
- `object`: str or None, taken from the first lot.
- `nature`: `"ordinary" | "simplified" | "framework"` or None.
- `opening`: an ISO date or None. This is the common opening date when every lot holds the same
  date. When any lot has none, or the lots disagree, it is None.
- `opening_time`: `"HH:MM"` or None. A lot **holds a time** when its `opening` has a time of day
  other than 00:00. `opening_time` is the common time when every lot holds the same date and the
  same held time. Otherwise it is None. A midnight value means "date only", so it never renders
  as « 00:00 ».
- `opening_varies`: bool. It is true when the lots that have an opening disagree on the date, or
  on the held time.
- `lots`: a list of `{"id", "label", "opening", "opening_time"}`, sorted by lot id. `label`,
  `opening` and `opening_time` may be None, and `opening_time` follows the same rule as above.

**Local time.** `AFI_TZ = timezone(timedelta(hours=1))` is a constant in
`proc_drafts/service.py`, documented as "Tunisia, UTC+1 all year, no daylight saving time". It
is a fixed offset, not `zoneinfo`, so the slim image needs no tzdata. A naive `opening` is read as
AFI local time. An aware one is used as it is. This is a module constant, not a settings field.
- `missing_documents`: a rule item built from `missing_documents_period`.

`opening_checklist` adds `checks`, a list with one rule item: the commission invitation.

A **rule item** is `{"rule_id", "kind", "status", "source", "due"}`. `due` is an ISO date or None.
The other values are copied from the `RuleResult`. The invitation rule is chosen by `nature`:

- `"simplified"` uses `simplified_commission_invitation`.
- `"ordinary"` uses `opening_commission_invitation`.
- Any other value, including `"framework"` and None, gives an item with `rule_id`, `kind`,
  `status` and `source` all None and `due` None. The document then says that the procedure is
  not identified, so the convocation rule is not determined, and it cites nothing.
- When `opening` is None, there is no trigger. `due` is then None, while the rule identity is
  still shown.

`REQUIRED_FIELDS` for each new kind is every fact key above. `EDITABLE_FIELDS` for each new kind
is `{"observations"}`, a wording paragraph with an empty default. The sets are disjoint, so the
existing test at `tests/test_service.py:89` covers the new entries.

The rules below are the guarantees. Each one has a named test.

1. **R1. Never invent a fact.**
   - The document text contains no fact value that is not in the draft's `fields`.
   - The draft's `fields` contain no value that is not read from `get_tender` or `deadline_for`.
   - Every `None` fact, and every fact Rassed does not hold, renders as the constant
     `BLANK = "………………… (à compléter à la main)"`. It never renders as "—", a default, or a guess.

   The facts Rassed does not hold are listed in "What does not exist". The checklist shows them
   as a section of BLANK lines under the heading « À compléter par la commission — information
   non tenue par Rassed ». The lines are:
   - composition de la commission et quorum;
   - nombre de plis reçus par lot;
   - liste des soumissionnaires;
   - pièces exigées par le cahier des charges;
   - garanties prévues par le cahier des charges, le cas échéant;
   - lieu de la séance.

   The identification block of both documents shows the date line and the time line. Each one is
   rendered from the held fact when it exists, and is a BLANK otherwise. A held time is never
   blanked.

   None of these lines carries a citation. The minutes show the same gaps where they fall:
   - the place, and the time when it is not held;
   - the members present;
   - a per-lot table with the columns lot, libellé, date d'ouverture, heure, plis reçus (BLANK)
     and observations (BLANK);
   - the missing-documents period, as a BLANK.

   Tests:
   - `test_opening_drafts.py::test_unheld_facts_render_as_blanks`;
   - `::test_every_digit_has_a_source`;
   - `::test_fields_read_only_allowed_lot_attributes`;
   - `::test_held_opening_time_is_rendered`: an opening at 10:30 renders « 10:30 » in both
     documents, and the time line is not a BLANK;
   - `::test_midnight_opening_renders_time_as_blank`: a date-only opening renders the time line
     as BLANK, and « 00:00 » appears nowhere.
2. **R2. Rule items carry only the rule data Rassed holds.** Each rule item renders its kind
   label from `RULE_KIND_LABEL` (`service.py:~207`), its status, and its `source` string exactly as
   held, for example "Art. 58".
   - A `to_confirm` status renders as « à confirmer (catalogue non confirmé) ».
   - No item shows a decree version. Each item shows the fixed text « version : non renseignée
     au catalogue ».
   - A rule whose `days` is null renders its `due` as BLANK, with « délai fixé par la commission ».

   Tests: `::test_to_confirm_rule_is_labelled_and_cites_only_its_source`,
   `::test_active_rule_has_no_to_confirm_label`, `::test_unknown_nature_cites_nothing`.
3. **R3. The minutes propose no award and no elimination.**
   - The builders never read `awardee`, `amount_tnd`, `commission_opinion`, `board_*` or
     `signature_date`.
   - Leave out the one fixed sentence `MINUTES_SCOPE_NOTE`, which reads « Ce procès-verbal consigne
     le déroulement de la séance d'ouverture ; Rassed ne propose ni attribution ni élimination,
     l'évaluation des offres relève de la commission compétente. » The rest of the minutes then
     contains none of the stems `attribu`, `adjudica`, `élimin`, `retenu`, `classement` or
     `moins-disant`, ignoring case.

   Tests: `::test_minutes_never_carry_post_award_facts` (it sets sentinel values on those
   fields), `::test_minutes_propose_no_decision`.
4. **R4. Minutes only once the session has started.**
   - `opening_minutes_from_tender` raises `DraftRejected` with « La séance d'ouverture n'a pas
     encore eu lieu. » if any lot's opening is still in the future at `now`.
   - When the lot holds a time, the test is on the datetime: the opening, in AFI local time, is
     compared with `now`. It is refused if `opening > now`, and accepted at exactly the opening
     minute.
   - When the lot holds no time (midnight), the test is on the date: the opening date is compared
     with `now.astimezone(AFI_TZ).date()`. It is refused if the opening date is later, and accepted
     from 00:00 AFI time on the opening day.
   - A lot with no opening at all is accepted, and its date and time render as BLANK.
   - The checklist has no date condition.

   Tests, with `now` pinned:
   - `::test_minutes_refused_one_minute_before_held_time`: opening at 10:30, `now` at 10:29
     AFI time.
   - `::test_minutes_accepted_at_held_time`: opening at 10:30, `now` at 10:30 AFI time.
   - `::test_minutes_refused_day_before_date_only_opening`: `now` at 23:59 AFI time on the day
     before.
   - `::test_minutes_accepted_on_date_only_opening_day`: `now` at 00:00 AFI time on the day,
     given in UTC as 23:00 the day before. This also proves the AFI_TZ conversion.
   - `::test_minutes_accepted_without_opening_date`.
5. **R5. Facts cannot be edited.** `edit_draft` on either new kind refuses every key except
   `observations`. This uses the existing mechanism at `service.py:150`.
   Test: `::test_facts_are_not_editable`, parametrised over `opening`, `lots`, `checks`,
   `missing_documents`, `reference` and `tender_n`.
6. **R6. Every step of a new kind's life is recorded, and its audit entries carry no wording and
   no names.**
   - Creation, edit, validation and discard each leave exactly one history event (`DraftEvent`)
     and one audit entry for each new kind. The audit entry has
     `action == f"proc_drafts.draft_{action}"` and `target == f"draft:{id}"`. It has one source,
     `SourceRef(kind="record", ref=f"tender:{n}")`. `details["kind"]` is the new kind.
   - `calculation` is `DraftCalculation(name="opening_checklist" | "opening_minutes",
     version="1", inputs={"tender_n", "lot_ids", "opening", "opening_time"},
     output={"rule_ids", "rule_statuses", "invitation_due"})`. The minutes use
     `invitation_due: None`.
   - These values are ints, ids, ISO dates, `HH:MM`, rule ids and status words only. They never
     include `object`, `reference`, a lot label or `observations`.

   Tests:
   - `::test_lifecycle_is_recorded`, parametrised over both new kinds. The positive half creates
     a draft, edits `observations` and validates it. It then creates a second draft for another
     tender and discards it.
     - It asserts that the history actions are `created`, `edited` and `validated`, and
       `created` and `discarded`.
     - It asserts that the four captured audit entries have the actions, target, source ref and
       `details["kind"]` above.
     - It fails if no event is captured.
   - `::test_audit_carries_no_wording`, the negative half, on the same captured entries. The
     object text, the observations text, the decision note and the actor's display name appear in
     no `AuditEvent.model_dump_json()`.
7. **R7. No model call.**
   - No file under `modules/proc_drafts` imports `modules.inference` or any model client.
   - The builders and renderers are pure code.

   Test: `::test_no_model_call_in_proc_drafts`. It scans every `.py` file in the module, outside
   tests, for `inference`, `openai`, `anthropic`, `ollama` and `langchain`.
8. **R8. The gate is unchanged for the new kinds.**
   - A second call for the same tender returns the same pending draft. This is the existing
     `(kind, target)` rule.
   - Both documents carry `BANNER_PENDING` twice while pending, plus the header label.
   - The validated and discarded renderings are the existing ones.
   - Rendering the same draft twice gives the same **extracted content** (`docx_text`) and the
     same `file_name`. Bytes are not guaranteed, because the existing ZIP members carry the save
     time (`documents.py:130`). This run does not change that for any kind.

   Tests:
   - `::test_one_pending_per_tender_and_kind`;
   - `::test_both_documents_marked_projet_a_valider`;
   - `::test_document_content_is_stable`: two renders of the same draft, with a different
     wall-clock time between them (monkeypatch the clock or sleep past a second), have equal
     `docx_text` and equal `file_name`. The test asserts nothing about bytes.
9. **R9. The database accepts exactly `DRAFT_KINDS`.** Migration `proc_drafts_0003` replaces
   `ck_drafts_kind` with the four kinds. Both of these must equal `set(DRAFT_KINDS)`:
   - the migrated database's constraint, read with `pg_get_constraintdef`;
   - `adapters/sql.py`'s declared constraint.

   Tests: `test_store_sql.py::test_kind_check_matches_draft_kinds`,
   `::test_opening_kinds_round_trip`.
10. **R10. Only draft editors create these drafts over HTTP.** The two new creation routes sit in
    `POLICY` with `DRAFT_EDITORS`. Every other role gets 403, and an anonymous caller gets 401.
    Tests:
    - `app/tests/test_api_drafts.py::test_opening_drafts_role_matrix`;
    - `::test_opening_draft_unknown_tender_is_404`;
    - `::test_opening_minutes_future_is_409`;
    - `app/tests/test_access.py::test_literal_matrix_equals_policy`, which already exists. It
      gains the two routes in `LITERAL_MATRIX` and its pinned count.

**Unknown tender.** `get_tender(n) == []` raises `DraftNotFound("Appel d'offres inconnu.")`, which
maps to 404.

**Language.** The documents are in French only, as the existing kinds are (`documents.py` has no
Arabic). The ruling asks for Arabic "where the existing kinds have it", and they do not.

**Rejected: making the blanks editable fields.** A person would then type dates, numbers of offers
or bidder names into the gate. Those values would have no provenance, and the gate's rule that
dates and numbers may not change would be broken. The blanks are filled by hand on the validated,
printed document.

**Rejected: building the documents in `proc_contracts`**, the way the penalty letter is built in
`proc_execution`. That design would spread the change over two modules and would need a second
router edit. The reminder pattern keeps the change inside `proc_drafts`.

## Work units

### U1: Opening kinds, builders and documents

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** none
- **Files:** each path is under `platform/modules/proc_drafts/`.
  - `contract.py`
  - `service.py`
  - `documents.py`
  - `tests/test_opening_drafts.py` (new)
  - `tests/test_service.py`, edited only if an existing assertion enumerates kinds and breaks. The
    current `award_letter` unknown-kind test stays as it is.
- **Change:**
  1. **`contract.py`:**
     - Extend `DraftKind` and `DRAFT_KINDS`, appending `"opening_checklist"` and
       `"opening_minutes"`.
     - Add both kinds to `EDITABLE_FIELDS` with `{"observations"}`.
     - Add both kinds to `REQUIRED_FIELDS`, using the fact keys listed in the Approach. The
       checklist also requires `checks`.
     - Add the two functions `opening_checklist_from_tender` and `opening_minutes_from_tender`,
       using the signatures in the Approach. Each is a lazy delegate to `service`, as
       `reminder_from_alert` is.
     - Update the module docstring's list of kinds.
  2. **`service.py`:**
     - Add the two builders, the private helpers `_tender_facts(lots)` and
       `_rule_item(rule_id, trigger)`, and the nature-to-rule map.
     - Add the `AFI_TZ` constant and a helper `_held_time(dt) -> str | None`. It returns
       `"HH:MM"` unless the time of day is 00:00.
     - Add `_session_started(opening, now) -> bool`. It compares datetimes when a time is held
       and dates when one is not, both in AFI time, as R4 says.
     - `_tender_facts` fills `opening`, `opening_time`, `opening_varies` and each lot's `opening`
       and `opening_time` exactly as the Approach defines them.
     - `_rule_item` calls `rules.deadline_for(rule_id, trigger)` when a trigger exists. With no
       trigger, it calls `rules.get_deadline(rule_id)` for the identity alone and sets `due`
       to None.
     - Build the `calculation` exactly as R6 says.
     - Raise `DraftNotFound` for an unknown tender, and `DraftRejected` for minutes before the
       session (R4). Use the `now` passed in, through the existing `_now` helper.
     - Default `observations` to `""`.
  3. **`documents.py`:**
     - Add `BLANK` and `MINUTES_SCOPE_NOTE` as module constants.
     - Add `_opening_checklist(doc, f)` and `_opening_minutes(doc, f)`, and register them in the
       dispatch dict at `:127`.
     - Use a local date helper that returns `BLANK` for None. Do not change `_date_fr`, because
       the existing kinds rely on its "—".
     - Render tables with `doc.add_table` as `_penalty` does.
     - Render the rule items as R2 says.
     - The identification block has a « Date d'ouverture » line and an « Heure » line.
       - Each line renders the held `opening` or `opening_time`, or BLANK.
       - The lots table has a time column with the same rule.
       - Never render a midnight time as « 00:00 ».
     - When `opening_varies` is true, render whichever header date or time line is None as BLANK,
       followed by « différentes selon les lots, voir le tableau ».
     - End the minutes with `MINUTES_SCOPE_NOTE`, then the line « Signatures des membres de la
       commission : à apposer à la main après validation », then a BLANK.
     - Put no issue numbers in code or text.
- **Tests:** these go in `tests/test_opening_drafts.py`, with fixtures copied from
  `tests/test_service.py`: the memory store and the autouse `trail` audit capture.
  - Build `TenderLot` objects directly.
  - Monkeypatch `modules.proc_contracts.contract.get_tender`.
  - For R2, monkeypatch `modules.proc_rules.contract.deadline_for` and
    `modules.proc_rules.contract.get_deadline` to return a `to_confirm` result and an `active`
    result.
  - One test runs against the real tracked catalogue, without monkeypatching rules, and asserts
    that the invitation item's `status` equals `get_deadline("opening_commission_invitation").status`.
    That keeps it true after the catalogue is confirmed.

  Every test named under R1 to R8, plus:
  - `test_unknown_tender_not_found`;
  - `test_lots_with_different_openings_blank_the_header_date`;
  - `test_lots_same_date_different_times_keep_date_blank_time`: the header shows the date, and
    the time line is BLANK with the "différentes" note;
  - `test_simplified_uses_working_day_invitation_rule`;
  - `test_invitation_due_is_three_days_before_opening`, using the real catalogue and a fixed
    opening date;
  - `test_checklist_without_opening_has_blank_due`.

  For `test_every_digit_has_a_source`:
  - Build a tender whose `reference`, `object`, `nature`, `lot` and `opening` are all None.
  - The allowed set is the tender number, the lot ids, and every digit run in the rule `source`
    strings returned.
  - Every digit run in `docx_text` of each kind must belong to the allowed set.
- **Done when:** `cd platform && pytest modules/proc_drafts -rs && lint-imports` is green, with
  no skips.

### U2: Database accepts the new kinds

- **Module:** `platform/modules/proc_drafts`
- **Depends on:** U1. Its test compares the constraint with `DRAFT_KINDS`.
- **Files:** each path is under `platform/modules/proc_drafts/`.
  - `migrations/proc_drafts_0003_opening_kinds.py` (new)
  - `adapters/sql.py`
  - `tests/test_store_sql.py`
- **Change:**
  - The new migration has `revision="proc_drafts_0003"` and `down_revision="proc_drafts_0002"`.
    Follow the style of 0002.
    - `upgrade` drops the `ck_drafts_kind` check on `proc_drafts.drafts`. It then recreates the
      check as `kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist',
      'opening_minutes')`.
    - `downgrade` restores the two-kind constraint. It deletes nothing, so it fails loudly if a
      row of a new kind exists. Say that in the docstring.
  - Never edit 0001 or 0002.
  - Change `adapters/sql.py:37` to the same four-kind constraint.
- **Tests:** these go in `tests/test_store_sql.py`, with the existing `integration` marker and
  the `temporary_database` fixture. Run them against PostgreSQL on a fresh, migrated database.
  - `test_kind_check_matches_draft_kinds`:
    - Read `pg_get_constraintdef` for `ck_drafts_kind` after `migrations.upgrade`.
    - Extract the quoted kinds.
    - Assert that they equal `set(DRAFT_KINDS)`.
    - Assert the same for the adapter `Table`'s `CheckConstraint.sqltext`.
  - `test_opening_kinds_round_trip`: insert and read back one draft of each new kind, holding a
    `lots` list and a None `opening`, through the SQL store.
- **Done when:** `cd platform && AFI_TESTS_FORBID_SKIPS=1 pytest modules/proc_drafts kernel/tests/test_migrations_all.py -rs`
  is green.

### U3: Creation routes, access policy, README

- **Module:** `platform/modules/proc_drafts` (http adapter), plus shared app and README lines.
- **Depends on:** U1. The routes call the new contract functions.
- **Files:**
  - `platform/modules/proc_drafts/adapters/http.py`
  - `platform/app/access.py`. This is a shared file. Add two `POLICY` entries only, next to
    `:63`. Change nothing else.
  - `platform/app/tests/test_api_drafts.py`
  - `platform/app/tests/test_access.py`. This file is shared with #48, which edits the same count
    line. That merge is handled at rebase. The changes here are:
    - Add `("POST", "/drafts/opening-checklists"): _PLAN` and
      `("POST", "/drafts/opening-minutes"): _PLAN` to `LITERAL_MATRIX`, next to the
      `/drafts/reminders` entry. `_PLAN` is defined at `:168` and equals `DRAFT_EDITORS`.
    - Raise the pinned count in `test_literal_matrix_equals_policy` (`:216-221`) by 2, in the
      term of the drafts group.
    - The parametrised `test_literal_matrix_through_the_app` and
      `test_literal_matrix_every_role` (`:224-241`) then cover both routes automatically. They
      only assert 403 for refused roles and "not 401 or 403" for allowed ones, so a 422 on an
      empty body is acceptable. Change nothing else in the file.
  - `README.md`. This is a shared file. Add two rows to the route table after the
    `POST /drafts/reminders` row (`:174`). Extend one sentence in the « Sas de confiance »
    section (`:237` and `:252`) to name the two new documents and the blank rule. Change nothing
    else.
- **Change:**
  - In `http.py`, add `OpeningIn(_Body)` with `tender_n: int`.
  - Add `POST /drafts/opening-checklists` and `POST /drafts/opening-minutes`, each with
    `status_code=201` and `response_model=Draft`. Copy `post_reminder` (`:76`) exactly for the
    actor, `created_by` and error mapping.
  - In `access.py`, map both routes to `DRAFT_EDITORS`.
  - Edit no other shared file. `app/api.py` already mounts the router.
- **Tests:** these go in `app/tests/test_api_drafts.py`, with the existing `signed_in_client`
  fixtures and memory stores. Monkeypatch `get_tender`.
  - `test_opening_drafts_role_matrix`: an editor role gets 201 for both routes. A role outside
    `DRAFT_EDITORS` gets 403. Anonymous gets 401.
  - `test_opening_draft_unknown_tender_is_404`.
  - `test_opening_minutes_future_is_409`.
  - `test_opening_draft_document_downloads`: create the draft, then GET
    `/drafts/{id}/document`. Expect 200 and a docx whose text contains `BANNER_PENDING`.
- **Done when:** `cd platform && pytest app/tests/test_api_drafts.py app/tests/test_access.py modules/proc_drafts -rs && lint-imports`
  is green.

## Dispatch waves

| Wave | Units | Why these can run together |
| --- | --- | --- |
| 1 | U1 | Defines the kinds and contract functions that U2 and U3 consume |
| 2 | U2, U3 | Both depend only on U1. U2 touches the migration, `sql.py` and `test_store_sql.py`. U3 touches `http.py`, `access.py`, `test_api_drafts.py`, `test_access.py` and `README.md`. They share no file. |

## Test strategy

The spec is the rules R1 to R10 above. Each rule has a named test. Each test builds input with a
known shape and asserts the rule, not the rendering code. For example, the digit-provenance test
fails if any number appears in a document without a source. The vocabulary test fails if the
minutes ever suggest a decision.

These are the commands, run from `platform/`:

- `lint-imports`
- `AFI_TESTS_FORBID_SKIPS=1 pytest -rs`, which includes the SQL integration tests on PostgreSQL
  at `localhost:5461`. The dispatcher provides the database.

No test needs AFI's data files. The tenders are built in the tests, and the rule catalogue is
tracked. The visual layout of the Word file is not covered by tests. A person opens one generated
file of each kind during verification.

## Edge cases

- **Unknown tender:** 404 or `DraftNotFound`.
- **A tender with one lot and no lot label:** the label renders as BLANK, not as a guessed
  "lot unique".
- **Lot opening dates:**
  - When the lots disagree, the header date is BLANK and the per-lot dates are shown.
  - When some lots have no date, the header date is BLANK.
  - When every lot has no date, the date is BLANK and the invitation `due` is BLANK.
- **Minutes timing:**
  - With a held time, the minutes are refused one minute before the opening and accepted at the
    opening minute.
  - With a date only, they are refused on the day before (at 23:59 AFI time) and accepted from
    00:00 AFI time on the day.
  - When some lots are in the future, the minutes are refused.
- **Opening time:** a held time is rendered. A midnight time renders as BLANK, never as « 00:00 ».
  A session genuinely held at 00:00 would be shown as "time not held", which is accepted.
- **Nature:** `framework` or None means the invitation rule is not determined, so nothing is
  cited.
- **Rule status:** a `to_confirm` rule is labelled. The test that uses the real catalogue follows
  `get_deadline().status`, so it stays true after the catalogue is confirmed.
- **`days: null`** (Art. 60): the due date is BLANK, with « délai fixé par la commission ».
- **A second creation for the same tender and kind** returns the same pending draft.
- **Facts change after creation:** a pending draft keeps the facts it was built from, as reminders
  do today. To rebuild it, a person discards it and creates it again. This is non-blocking and
  documented here.
- **Editing:** an edit of `observations` with more than 2000 characters is refused by the existing
  check.

## Project rules

- **Numbers from code.**
  - The only computed value is the invitation date, from `proc_rules.deadline_for`.
  - Every other value is copied from `proc_contracts`.
  - Nothing comes from a model.
- **Humans decide.**
  - Rassed creates both kinds as pending, under « projet à valider ».
  - Validation and discard need `DRAFT_VALIDATORS`.
  - Nothing is sent or signed. The minutes say that signatures are applied by hand.
  - The minutes propose no award and no elimination (R3).
- **Data protection.**
  - There is no model call (R7).
  - The documents never read bidder data, awardee or amounts, which Rassed does not hold at
    opening anyway.
  - Audit entries hold no wording and no names (R6).
- **Citations.**
  - Each rule item shows its kind label (legal, contractual, internal or recommendation) and its
    held `source`.
  - Unconfirmed rules are labelled « à confirmer ».
  - A version is never invented (R2).
  - Confirming the catalogue is #73, not this run.
- **Languages.** The documents are in French, matching the existing kinds, which have no Arabic.
  Identifiers are in English.
- **Module boundaries.** `proc_drafts` imports only `proc_contracts.contract`,
  `proc_rules.contract` and `audit.contract`. All three are allowed by the independence contract
  in `platform/pyproject.toml:60-75`.
- **No settings field** is added.

## Interaction surface

- **Contract consumers.**
  - `DraftKind` grows. It types the `GET /drafts?kind=` filter (`http.py:52`) and the response
    model, so the OpenAPI enum widens automatically.
  - `proc_execution` calls `create_draft("penalty_letter", ...)`
    (`proc_execution/service.py:202`). It is unaffected.
  - `web/` has no reference to draft kinds, from a grep.
- **Module boundaries.** There are two new lazy imports, `proc_contracts.contract` (already used)
  and `proc_rules.contract` (new for `proc_drafts`). `lint-imports` checks both.
- **Schema.**
  - There is one new migration. It replaces a CHECK constraint and adds no table or column.
  - `kernel/tests/test_migrations_all.py` needs no edit.
  - CI starts from an unmigrated database, and 0003 runs after 0002 by `down_revision`.
- **Roles.**
  - Creation needs `DRAFT_EDITORS`: `procurement_officer`, `committee_secretariat` and
    `director_general`.
  - Reading needs `READ_TENDERS`.
  - Validation and discard need `DRAFT_VALIDATORS`.
  - Any other role gets 403.
- **Events and jobs.** None. Drafts are created on request only.
- **Screens.** None in this run. The console is #113, and it will list the new kinds through
  `GET /drafts`.
- **Shared files** with the concurrent #48 branch:
  - `platform/app/access.py` (U3, two appended policy lines);
  - `platform/app/tests/test_access.py` (U3: two matrix entries and the pinned count, which #48
    also changes, resolved at rebase);
  - `README.md` (U3, rows in the drafts area only).

  This plan does not touch `app/api.py`, `kernel/config.py` or
  `kernel/tests/test_migrations_all.py`.

## Risks and open questions

- **BLOCKING:** none.
- Open blocker issues: #7, #8 and #11 are closed. The related #73 (catalogue confirmation) is
  open. This plan only labels unconfirmed rules, as R2 says.
- **Non-blocking, thin substance.** Most of each document is blanks, because Rassed holds no
  commission, offers, bidders or required documents. A follow-up issue could capture opening
  facts as data with provenance, so later documents fill more. That needs a decision on where
  that data lives and who enters it.
- **Non-blocking, Arabic.** No draft document has Arabic. Adding Arabic and RTL to all four kinds
  is a separate follow-up, so the gate's documents stay consistent.
- **Non-blocking, time zone.** R4 compares in AFI local time, through the fixed `AFI_TZ`
  (UTC+1). If Tunisia ever brought back daylight saving time, the boundary would be off by one
  hour in summer. The fixed offset is chosen over `zoneinfo` so that the slim image needs no
  tzdata.

## Verification

1. Run `lint-imports` and `AFI_TESTS_FORBID_SKIPS=1 pytest -rs` from `platform/`.
2. Start the stack and sign in as a procurement officer.
   1. `POST /drafts/opening-checklists {"tender_n": <n>}` for a tender that exists in the
      imported data, then `GET /drafts/{id}/document`. Open the docx. It shows the banner twice,
      the tender identity, the lots, the invitation date labelled « à confirmer », and the
      blanks.
   2. Repeat with `/drafts/opening-minutes`.
   3. Validate the draft as `director_general`. The header changes to the validated line.
3. A regression shows up as a 500 on `GET /drafts/{id}/document`, from a `KeyError` in the
   dispatch, or as an `IntegrityError` on insert, from a CHECK drift. U2's test catches the
   second.

## Out of scope

- Any screen.
- Arabic in draft documents.
- Confirming catalogue rules or versions (#73).
- Capturing opening-session data: members, offers or bidders.
- Changing the existing kinds or the edit mechanism.
- A digit guard on wording fields. The existing kinds do not have one either, and computed facts
  are already protected by key.

## Design review

One round of Codex (`gpt-6.1-sol`, effort `max`, read-only), with an audit run and a red-team run.
The decision-maker ruled on the findings after the round. There was no second round.

- **Audit verdict:** SOUND WITH FIXES
- **Red team verdict:** SOUND WITH FIXES

**Raised and fixed:**

1. **U3 left out `app/tests/test_access.py`.** Both runs raised this as major.
   `test_literal_matrix_equals_policy` (`:216-221`) requires `LITERAL_MATRIX` to equal `POLICY`,
   and it pins their count. The two new policy entries would have broken it. The file is now in
   U3's file list, with the two `_PLAN` entries and a count raised by 2. The R10 tests and the
   Interaction surface list it, as the decision-maker ruled. The overlap on the count line with
   #48 is resolved at rebase.
2. **The new kinds' history and audit had no positive assertion.** The audit run raised this as
   major. The old R6 test only checked that text was absent, so it would have passed with zero
   captured events. R6 now requires one history event and one audit entry for each of create,
   edit, validate and discard, per new kind. Each audit entry is checked for its action,
   `draft:<id>` target, `tender:<n>` source and `details.kind`.
   `test_lifecycle_is_recorded` is parametrised over both kinds and fails on zero events. The
   negative test now runs on the same captured entries, and also checks the decision note.
3. **The opening time is held.** The audit run raised this as minor, and the red team as major,
   because the minutes could precede a known session time. The plan wrongly said that nobody
   holds the time. `tracking_xlsx.py:37-38` keeps hours and minutes. Per the ruling:
   - A non-midnight time is a held fact. It is rendered in both documents and is never blanked.
   - A midnight time stays a BLANK.
   - R4 compares datetimes when a time is held and dates when it is not, in AFI time, through a
     fixed `AFI_TZ = UTC+1`.
   - Boundary tests on both sides pin `now`: 10:29 refused and 10:30 accepted, and the day before
     at 23:59 refused and 00:00 AFI accepted. The accepted case is given in UTC, to prove the
     conversion.
   - The checklist's "heure et lieu" blank became "lieu".
   - The old non-blocking note about midnight in Tunis is replaced by the fixed-offset note.
4. **The plan claimed byte-identical documents.** Both runs raised this as minor.
   `documents.py:130` writes the ZIP members with the save time. Of the two options in the
   ruling, I chose to state the guarantee on extracted content. Making bytes stable only for the
   new kinds would need a second save path in `build_docx` that the existing kinds do not take,
   which splits the renderer for no user-visible gain. Changing it for every kind is outside this
   scope. R8 now guarantees equal `docx_text` and `file_name`. `test_document_content_is_stable`
   renders under two clocks and asserts nothing about bytes. The Current state section is
   corrected.

**Raised and rejected:** none.

**Could not be checked** by Codex:

- the unbuilt code, migrations and routes;
- PostgreSQL behaviour of migration 0003;
- the full test suite (its fixtures write files);
- the Word layout;
- the timing of #48's dispatch.

The SQL integration tests in U2 and the manual opening of one docx per kind in Verification cover
the first four.
