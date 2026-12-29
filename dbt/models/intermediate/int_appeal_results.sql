-- One row per appealed request, across all levels. One overturned level is enough.
select
    request_id,
    max(appeal_level) as appeal_levels,
    case
        when bool_or(appeal_outcome = 'overturned') then 'overturned'
        when bool_or(appeal_outcome is null) then 'pending'
        else 'upheld'
    end as appeal_result
from {{ ref('stg_appeals') }}
group by request_id
