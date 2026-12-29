-- One row per prior authorization request, using the latest version received.
with versions as (
    select
        *,
        row_number() over (partition by resource_id order by version desc, last_updated desc) as recency
    from {{ source('raw', 'fhir_resources') }}
    where resource_type = 'Claim' and payload ->> '$.use' = 'preauthorization'
)

select
    resource_id as request_id,
    {{ ref_id('$.insurer.reference') }} as plan_id,
    {{ ref_id('$.patient.reference') }} as member_id,
    payload ->> '$.item[0].productOrService.coding[0].code' as service_code,
    (payload ->> '$.item[0].category.coding[0].code') = 'pharmacy' as is_drug,
    case payload ->> '$.priority.coding[0].code'
        when 'stat' then 'expedited'
        else 'standard'
    end as priority,
    {{ extension('channel', '$.valueCode') }} as channel,
    {{ utc("payload ->> '$.created'") }} as submitted_at,
    {{ utc(extension('received-at', '$.valueDateTime')) }} as received_at,
    coalesce(cast({{ extension('timeframe-extended', '$.valueBoolean') }} as boolean), false) as is_extended,
    payload ->> '$.status' as status,
    -- The note itself stays in raw. It is free text from outside and may hold PHI or instructions.
    json_array_length(coalesce(payload -> '$.supportingInfo', '[]')) > 0 as has_clinical_note,
    version as versions_received
from versions
where recency = 1
