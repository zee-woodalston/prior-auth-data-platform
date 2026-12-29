-- The work queue: received, not decided, measured at the as_of moment.
{% set as_of = "(cast('" ~ var('as_of') ~ "' as timestamptz) at time zone 'UTC')" %}

select
    request_id,
    plan_id,
    service_code,
    service_category,
    priority,
    channel,
    received_at,
    due_at,
    is_extended,
    has_clinical_note,
    round({{ hours_between(as_of, 'due_at') }}, 2) as hours_until_due,
    {{ as_of }} as as_of
from {{ ref('fct_prior_auth_requests') }}
where decided_at is null
