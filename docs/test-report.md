# Test report (U12)

Date: 2026-11-25. Command: `scripts/test.sh` (runs `pytest tests` in `.venv`). Python 3.13.9, pytest 8.3.5.

## Result
| Run | Result | Time |
|---|---|---|
| Fresh `git clone` of the last commit (before U12 changes) | 191 passed | 59 s |
| Working tree at the end of U12 (with coverage) | **229 passed**, 0 failed, 0 skipped, 1 warning | 69 s |

The warning is a deprecation notice inside a library (`starlette` test client uses an old `anyio` name). It is not ours.
The U12 additions (38 tests) ran in the working folder only, not from a fresh clone, because they were not yet committed when I finished. The task running beside me (U11-F) committed part of my work with its own commit, so check that the last commit contains all of it.

## What is covered
| Level | Tests | Where |
|---|---|---|
| Unit | 93 | `tests/unit`: capacity rules, clock and config, layout, scheduling, understanding |
| Integration | 109 | `tests/integration`: booking, conversation, API, web flow, migrations, database reset, **security (new, 22)** |
| End to end | 1 (new) | `tests/e2e`: two drivers chat and pick in parallel over HTTP, replay, coordinator view, database invariants |
| Concurrency | 12 | `tests/concurrency`: multi-process races, repeated 210-driver race, crossed heavy loads, 35-message spike |
| Regression | 14 (new) | `tests/regression`: one per bug, named `test_regression_<bug>` |

Slowest test: `test_two_hundred_ten_driver_races`, about 56 to 65 s (it is 91% of the run time). Every other test is under 0.5 s.

## Regression tests (one per bug found in this project)
1. Role-impersonation and SQL-looking text became a booking intent (U05).
2. A negated request ("do not book...") was treated as booking (language review).
3. An idempotency key reused across operations was not a conflict (U04).
4. Expiry notices were lost when another transaction ran the expiry (U04).
5. An empty option set left an older set valid (U04).
6. Release did not record whether the slot was still safe (U04).
7. A question naming a slot booked it (U11 review). Its fix was written by someone else in the same working folder while I worked; the regression test passes with that fix and fails without it.
8. Oversized request bodies were read in full (found in U12, fixed).
9. 414 scratch test files were committed to git (found in U12, fixed).

Confirmed: tests 7, 8 and 9 fail on the previous commit and pass now. Tests 1 to 6 guard fixes that were already in the commit, so they were not shown failing; each had a longer test already (`test_booking.py`, `test_understanding.py`) that did fail before its fix.
Further audit: `test_ladder5_same_words_on_two_shipments_are_not_merged` and `test_ladder5_legitimate_repeated_messages_are_each_processed` cover inappropriate retry merging; `test_ladder5_duplicate_retry_on_second_thread_same_reply_nothing_new` covers a true retry. `test_turn_lock_expired_claim_is_taken_over_and_old_worker_is_fenced_out` covers stale-worker fencing. This is a partial mapping, not a completed audit of every project fix.

One reviewer finding has no regression test: the web page's "No longer available" note (U08). It is page script; the suite only checks that the page files load nothing from the internet and that the API flow works. It needs a browser test, which is not set up.

## Coverage (`scripts/test.sh --cov=setuhaul --cov-report=term-missing`)
Total **93%** of 2,212 statements.
| Area | Coverage |
|---|---|
| capacity | 96% |
| booking | 96% |
| conversation (agent 90%, tools 94%, understanding 92%) | 91% combined |
| API | 96% |
| database (connection 83%, migrate 89%) | 85% |
| language-model slot | 92% |
| scheduling | 96%; the comparison script is 61% |

Target (85%+ on capacity, booking, conversation) is met. Gaps, with reasons:
- `conversation/agent.py` (58 lines): rare reply branches such as unusual answers to clarifying questions and some race fallbacks. Worth more tests, none covers a safety rule.
- `booking/service.py` (21 lines) and `capacity` (6): defensive branches (bad input already blocked earlier, fallbacks after a refused database write).
- `db/connection.py` lines 19-20: the "could not enable WAL" error. It needs a database that refuses WAL; not reproduced.
- `scheduling/comparison.py` 61%: its command-line printing and the synthetic stress set. This is the part U10 review marked CHANGES NEEDED (rework S10b); I did not test it further because it is about to change.
- Child processes started by the multi-process race tests are not measured, so the real figure for the booking code is a little higher. Line coverage does not prove the logic is right; the race tests and invariant queries are what prove no double booking.

## Timings and scale
- 35 messages across two facilities (spike test): 0.3 s. Ten drivers for one slot across processes: one winner, 0.3 s.
- 210 repeated races: no overlapping dock bookings and no duplicate current shipments (invariant queries run after each round).
- Measured on one laptop with a small database. This says nothing about 6 facilities and 360 loads a day on real storage.

## Defects found and fixed in U12
1. No limit on request body size (now 16 KB, 413 / 411).
2. Scratch test folders tracked in git (removed; ignored).

## Known limits
- The shared working folder was edited by another task while I tested. For a while the full suite showed 2 failures in the shared folder (a scenario-conversation test and a database-reset test) that did not appear in a fresh clone, and they were gone on the next run. I believe they came from files changing mid-run, but I did not prove it. Run the suite again before release.
- `deliverables/04_scenario_run/` is regenerated by that other task; I did not touch it, and my run order did not depend on it.
- U10 (scheduling comparison) is still CHANGES NEEDED, task S10b; U11 review findings (metrics, waiting-time measure) are being handled by that other task and are not verified here.
- No browser test, no load test beyond the spike test, no network test, no dependency vulnerability scan (offline).
- Security gaps are listed in `docs/security_review.md`, section 11.
