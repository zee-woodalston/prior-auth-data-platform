select
    resource_id as appeal_id,
    {{ ref_id('$.focus.reference') }} as request_id,
    cast(right(payload ->> '$.code.coding[0].code', 1) as integer) as appeal_level,
    {{ utc("payload ->> '$.authoredOn'") }} as filed_at,
    {{ utc("payload ->> '$.lastModified'") }} as decided_at,
    payload ->> '$.businessStatus.coding[0].code' as appeal_outcome
from {{ source('raw', 'fhir_resources') }}
where resource_type = 'Task' and payload ->> '$.code.coding[0].code' like 'appeal-level-%'
qualify row_number() over (partition by resource_id order by version desc, last_updated desc) = 1
