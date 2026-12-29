-- Decisions by one dimension at a time. The MCP server applies small-cell rules to these.
{% set dimensions = ['service_category', 'channel', 'denial_reason'] %}

{% for dimension in dimensions %}
select
    plan_id,
    report_year,
    priority,
    '{{ dimension }}' as dimension,
    {{ dimension }} as segment,
    count(*) as decided,
    count(*) filter (where final_outcome = 'approved') as approved,
    count(*) filter (where final_outcome = 'denied') as denied,
    count(*) filter (where is_late) as late
from {{ ref('fct_prior_auth_requests') }}
where decided_at is not null and {{ dimension }} is not null
group by all
{% if not loop.last %}union all{% endif %}
{% endfor %}
