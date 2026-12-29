-- One row per active prior authorization request for a medical item or service.
-- Drug requests are outside the CMS-0057-F metrics. Member ids stop here.
with joined as (
    select
        c.request_id,
        c.plan_id,
        p.line_of_business,
        c.service_code,
        s.service_category,
        c.priority,
        c.channel,
        c.submitted_at,
        c.received_at,
        c.is_extended,
        c.has_clinical_note,
        d.decided_at,
        d.initial_outcome,
        d.denial_reason,
        a.appeal_result,
        c.received_at
        + to_hours(cast(t.decision_hours + case when c.is_extended then 336 else 0 end as integer)) as due_at
    from {{ ref('stg_claims') }} as c
    inner join {{ ref('plans') }} as p on c.plan_id = p.plan_id
    inner join {{ ref('services') }} as s on c.service_code = s.service_code
    inner join {{ ref('decision_timeframes') }} as t
        on
            p.line_of_business = t.line_of_business
            and c.priority = t.priority
            and c.received_at >= t.received_from
            and c.received_at < t.received_before
    left join {{ ref('int_first_decisions') }} as d on c.request_id = d.request_id
    left join {{ ref('int_appeal_results') }} as a on c.request_id = a.request_id
    where c.status = 'active' and not c.is_drug
)

select
    request_id,
    plan_id,
    line_of_business,
    service_code,
    service_category,
    priority,
    channel,
    submitted_at,
    received_at,
    is_extended,
    has_clinical_note,
    due_at,
    decided_at,
    cast(year(decided_at) as integer) as report_year,
    {{ hours_between('received_at', 'decided_at') }} as decision_hours,
    decided_at > due_at as is_late,
    initial_outcome,
    denial_reason,
    appeal_result,
    case
        when initial_outcome is null then null
        when appeal_result = 'overturned' then 'approved'
        when initial_outcome = 'partial' then '{{ var("partial_approval_counts_as") }}'
        else initial_outcome
    end as final_outcome
from joined
