select request_id from {{ ref('fct_prior_auth_requests') }} where decided_at < received_at
