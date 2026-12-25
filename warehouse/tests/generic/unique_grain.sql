{#
  Fails if any combination of the given columns appears more than once: the
  model's grain is not unique. dbt's built-in unique test takes one column;
  this one takes several, for example station, date and element.

  Each row this query returns is a duplicated key with its count.
#}
{% test unique_grain(model, columns) %}

select
    {{ columns | join(', ') }},
    count(*) as row_count
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1

{% endtest %}
