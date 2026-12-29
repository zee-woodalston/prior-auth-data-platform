# Metric definitions

Where each number comes from, which choices are CMS's and which are mine. The main sources are
[42 CFR 422.122(c)](https://www.ecfr.gov/current/title-42/section-422.122), the CMS
[metrics template](https://www.cms.gov/files/document/prior-authorization-metrics-reporting-overview-template.pdf)
and the CMS [FAQ](https://www.cms.gov/initiatives/burden-reduction/overview/interoperability/frequently-asked-questions/improving-prior-authorization-processes).
Check them before relying on this page, because a
[proposed rule](https://www.cms.gov/files/document/proposed-metrics-updates-rule-4-two-pager-10apr26-final-508-compliant.pdf)
would change several of these metrics.

## Metrics

| Metric | Numerator | Denominator | Status |
|---|---|---|---|
| `standard_approved`, `expedited_approved` | Approved, including after appeal | Decided requests of that priority | Required |
| `standard_denied`, `expedited_denied` | Still denied after any decided appeal | Decided requests of that priority | Required |
| `standard_approved_after_appeal` | Overturned at any level | Requests with a completed appeal | Required |
| `expedited_approved_after_appeal` | Overturned at any level | Requests with a completed appeal | Optional |
| `extended_then_approved` | Timeframe extended, then approved | All decided requests | Required |
| `*_mean_hours`, `*_median_hours` | Receipt to first final decision | | Required |
| `*_decided_on_time` | Decided by the deadline | Decided requests of that priority | Added here |

The rule also requires a list of the items and services that need prior authorization. That is a
document, not a metric, and it is not produced here.

## Following CMS

* **Drugs are left out.** The current metrics cover medical items and services only.
* **The clock starts when the payer receives the request**, not when the provider sends it, and
  runs in calendar time.
* **Approved includes approved after appeal**, and denied includes denied after appeal.
* **All appeal levels count together.**
* **Each request counts once**, even when several belong to one episode of care.
* **Deadlines**: 72 hours for expedited requests. For standard requests, 7 calendar days when received
  from January 1, 2026, and 14 before that. Marketplace plans are exempt from the new timeframes, so
  they are held to 15 days. An extension adds up to 14 days, and the full 14 are allowed here.

## My choices

I did not find these settled in the sources above. Each one would need a compliance owner's decision.

| Question | Choice here | Why |
|---|---|---|
| How to count a partial approval | As denied, configurable | The cautious reading. The report shows the effect of the other one |
| Which year a request belongs to | Year of the decision, in UTC | A request is reported once its outcome exists |
| Undecided requests | Left out of the shares, listed in the open queue | They have no outcome yet |
| Cancelled requests | Left out | No decision was needed |
| Pending appeals | The original outcome stands | It can still change |
| Resubmitted requests | Latest version counts, once | A correction is not a new request |
| Time to decision when appealed | Time to the first final decision | The appeal has its own clock |
