{# Read FHIR JSON. Every timestamp becomes UTC here, so no later model handles offsets. #}

{% macro utc(expression) -%}
    (cast({{ expression }} as timestamptz) at time zone 'UTC')
{%- endmacro %}

{% macro ref_id(path) -%}
    split_part(payload ->> '{{ path }}', '/', 2)
{%- endmacro %}

{% macro extension(name, value_path) -%}
    (
        list_filter(
            cast(payload -> '$.extension' as json[]),
            lambda e: (e ->> '$.url') = '{{ var("fhir_ext") }}/{{ name }}'
        )[1] ->> '{{ value_path }}'
    )
{%- endmacro %}

{% macro hours_between(start, finish) -%}
    (epoch({{ finish }}) - epoch({{ start }})) / 3600.0
{%- endmacro %}
