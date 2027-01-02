{{ name | escape | underline }}

.. automodule:: {{ fullname }}

{% if modules %}
.. autosummary::
   :toctree:
   :recursive:

{% for item in modules %}
   {{ item }}
{%- endfor %}
{% endif %}
