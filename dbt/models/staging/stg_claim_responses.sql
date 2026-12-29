-- Every response, including interim "pended" ones. Codes are from X12 list 306.
select
    resource_id as response_id,
    {{ ref_id('$.request.reference') }} as request_id,
    {{ utc("payload ->> '$.created'") }} as responded_at,
    case {{ extension('review-action', '$.valueCodeableConcept.coding[0].code') }}
        when 'A1' then 'approved'
        when 'A2' then 'partial'
        when 'A3' then 'denied'
        when 'A4' then 'pended'
    end as review_action,
    {{ extension('denial-reason', '$.valueCodeableConcept.coding[0].code') }} as denial_reason
from {{ source('raw', 'fhir_resources') }}
where resource_type = 'ClaimResponse' and payload ->> '$.status' = 'active'
qualify row_number() over (partition by resource_id order by version desc, last_updated desc) = 1
