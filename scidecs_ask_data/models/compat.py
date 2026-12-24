# -*- coding: utf-8 -*-
"""Small shims so one code base installs on Odoo 17, 18, 19 and 20."""
import odoo
from odoo import models, release
from odoo.exceptions import AccessError

ODOO_MAJOR = int(str(release.version_info[0]).split("~")[-1].split(".")[0])

# Odoo 19+ ignores ``_sql_constraints``; ``models.Constraint`` does not exist on
# Odoo 17 and 18. Both forms yield the same PostgreSQL constraint name.
HAS_CONSTRAINT = hasattr(models, "Constraint")

# ``type='json'`` is a deprecated alias of ``jsonrpc`` since Odoo 19.
JSON_ROUTE = "jsonrpc" if ODOO_MAJOR >= 19 else "json"


def sql_constraints(namespace, *specs):
    """Declare ``(key, definition, message)`` constraints in a model body."""
    if HAS_CONSTRAINT:
        for key, definition, message in specs:
            namespace["_%s" % key] = models.Constraint(definition, message)
    else:
        namespace["_sql_constraints"] = [tuple(spec) for spec in specs]


def has_field(env, model, field):
    return field in env[model]._fields


def translator(env):
    """``env._`` came with Odoo 18."""
    return env._ if hasattr(env, "_") else odoo._


def can_read(env, model):
    """Whether the current user has the right to read ``model`` (``has_access`` came with Odoo 18)."""
    Model = env[model]
    if hasattr(Model, "has_access"):
        return Model.has_access("read")
    return Model.check_access_rights("read", raise_exception=False)


def describe_fields(env, model, attributes):
    """``fields_get`` with the attributes ``groupable`` and ``aggregator``, which Odoo 17 does not have."""
    Model = env[model]
    if ODOO_MAJOR >= 18:
        return Model.fields_get(attributes=attributes + ["groupable", "aggregator"])
    described = Model.fields_get(attributes=attributes + ["group_operator"])
    for name, info in described.items():
        spec = "%s:month" % name if info["type"] in ("date", "datetime") else name
        info["groupable"] = _supported(Model, Model._read_group_groupby, spec)
        operator = info.pop("group_operator", None)
        info["aggregator"] = operator if operator and _supported(
            Model, Model._read_group_select, "%s:%s" % (name, operator)) else None
    return described


def _supported(Model, builder, spec):
    try:
        builder(spec, Model._where_calc([]))
        return True
    except (ValueError, AccessError):
        return False
