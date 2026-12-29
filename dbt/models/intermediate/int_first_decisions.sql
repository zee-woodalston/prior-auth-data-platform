-- The first final decision on each request. A pended response is not a decision.
select
    request_id,
    responded_at as decided_at,
    review_action as initial_outcome,
    denial_reason
from {{ ref('stg_claim_responses') }}
where review_action <> 'pended'
qualify row_number() over (partition by request_id order by responded_at, response_id) = 1
