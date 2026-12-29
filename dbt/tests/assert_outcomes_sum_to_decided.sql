-- Approved and denied must account for every decision.
select plan_id, report_year, sum(numerator) as outcomes, any_value(denominator) as decided
from {{ ref('mart_cms_metrics') }}
where metric in ('standard_approved', 'standard_denied')
group by all
having sum(numerator) <> any_value(denominator)
