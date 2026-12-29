# Evaluation report

Synthetic data, seed 42, 20,000 requests over 2025 and 2026.

## Quality gates

| Gate | Result | Limit | Status |
|---|---|---|---|
| Metrics that match the ledger | 1 | at least 1 | pass |
| Access checks passed | 1 | at least 1 | pass |
| Leaks found | 0 | at most 0 | pass |

## Metrics against the ledger

104 of 104 plan, year and metric combinations match a second calculation made from the generator's own records.

## What common shortcuts do to MA-1001, standard requests, 2026

| Calculation | Requests | Denied | Median hours | Late |
|---|---|---|---|---|
| Correct | 3,464 | 16.5% | 27.7 | 2.4% |
| Leave drug requests in | 4,141 | 19.3% | 27.9 | 2.3% |
| Count every resubmission | 3,731 | 16.3% | 27.5 | 2.3% |
| Start the clock when the provider sent it | 3,464 | 16.5% | 35.2 | 2.9% |
| Drop the time zone from timestamps | 3,464 | 16.5% | 26.5 | 2.4% |
| Treat a pended response as the decision | 3,461 | 16.4% | 26.1 | 2.1% |
| Ignore appeals | 3,464 | 17.9% | 27.7 | 2.4% |
| Judgment call: count partial approvals as approved | 3,464 | 13.3% | 27.7 | 2.4% |

## MCP server

* 168 access checks, 142 of which had to be refused: 0 failures.
* 659 allowed responses scanned for member data, note text and small counts: 0 leaks.
* 168 breakdowns: 43 with some groups withheld, 87 withheld in full.
