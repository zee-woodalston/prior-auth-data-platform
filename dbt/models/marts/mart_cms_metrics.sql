-- The prior authorization metrics payers post each year (42 CFR 422.122(c) and its
-- counterparts), one row per plan, year and metric. Numerator and denominator are kept, and a
-- share with nothing to divide by is null instead of 0.
with decided as (
    select * from {{ ref('fct_prior_auth_requests') }} where decided_at is not null
),

grid as (
    select plan_id, report_year, priority
    from (select distinct plan_id, report_year from decided)
    cross join (values ('standard'), ('expedited')) as v (priority)
),

by_priority as (
    select
        g.plan_id,
        g.report_year,
        g.priority,
        count(d.request_id) as decided,
        count(*) filter (where d.final_outcome = 'approved') as approved,
        count(*) filter (where d.final_outcome = 'denied') as denied,
        count(*) filter (where d.appeal_result in ('overturned', 'upheld')) as appeals_decided,
        count(*) filter (where d.appeal_result = 'overturned') as overturned,
        count(*) filter (where not d.is_late) as on_time,
        avg(d.decision_hours) as mean_hours,
        median(d.decision_hours) as median_hours
    from grid as g
    left join decided as d
        on g.plan_id = d.plan_id and g.report_year = d.report_year and g.priority = d.priority
    group by all
),

extended as (
    select
        plan_id,
        report_year,
        count(*) as decided,
        count(*) filter (where is_extended and final_outcome = 'approved') as extended_approved
    from decided
    group by all
),

shares as (
    select plan_id, report_year, priority || '_approved' as metric, approved as numerator, decided as denominator
    from by_priority
    union all
    select plan_id, report_year, priority || '_denied', denied, decided from by_priority
    union all
    select plan_id, report_year, priority || '_approved_after_appeal', overturned, appeals_decided from by_priority
    union all
    select plan_id, report_year, priority || '_decided_on_time', on_time, decided from by_priority
    union all
    select plan_id, report_year, 'extended_then_approved', extended_approved, decided from extended
),

times as (
    select plan_id, report_year, priority || '_mean_hours' as metric, decided as denominator, mean_hours as value
    from by_priority
    union all
    select plan_id, report_year, priority || '_median_hours', decided, median_hours from by_priority
)

select
    plan_id,
    report_year,
    metric,
    'percent' as unit,
    cast(numerator as bigint) as numerator,
    cast(denominator as bigint) as denominator,
    round(100.0 * numerator / nullif(denominator, 0), 4) as value
from shares
union all
select
    plan_id,
    report_year,
    metric,
    'hours' as unit,
    null as numerator,
    cast(denominator as bigint) as denominator,
    round(value, 4) as value
from times
