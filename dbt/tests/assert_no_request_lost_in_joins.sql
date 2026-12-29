-- An unknown plan, service or timeframe would drop a request silently. Fail instead.
select c.request_id
from {{ ref('stg_claims') }} as c
left join {{ ref('fct_prior_auth_requests') }} as f on c.request_id = f.request_id
where c.status = 'active' and not c.is_drug and f.request_id is null
