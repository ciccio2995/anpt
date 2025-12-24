"""Auto-documentazione Swagger per Flask + Flasgger.

Flasgger inserisce nello spec solo le route che hanno una docstring Swagger YAML (con '---')
oppure usano @swag_from. In un progetto reale è facile dimenticare la doc su qualche endpoint.

Questa utility aggiunge una docstring minimale alle route /api/* che non ne hanno una,
così Swagger UI mostra sempre l'intera superficie API.
"""


def _tag_from_rule(rule_str: str) -> str:
    # /api/sites/123/wp/publish -> Sites
    parts = [p for p in rule_str.split("/") if p]
    if len(parts) >= 2 and parts[0] == "api":
        return parts[1].replace("-", " ").title()
    return "API"


def _make_min_doc(rule, methods) -> str:
    """Crea una docstring Swagger minimale.

    Nota: con funzioni Flask multi-method (es. GET+POST sulla stessa view),
    Flasgger userà questa doc come base. Per avere schema perfetto per ogni metodo
    conviene aggiungere doc YAML specifiche nelle route.
    """
    tag = _tag_from_rule(rule.rule)

    params = []
    for arg in sorted(rule.arguments):
        params.append(
            "  - name: {name}\n"
            "    in: path\n"
            "    required: true\n"
            "    type: string\n".format(name=arg)
        )

    # Body placeholder per metodi che tipicamente ricevono payload
    body = ""
    if any(m in methods for m in ("POST", "PUT", "PATCH")):
        body = (
            "  - name: body\n"
            "    in: body\n"
            "    required: false\n"
            "    schema:\n"
            "      type: object\n"
        )

    doc = (
        "---\n"
        "tags:\n"
        "  - {tag}\n"
        "summary: {summary}\n"
        "parameters:\n".format(tag=tag, summary=rule.rule)
    )

    if params:
        doc += "".join(params)
    if body:
        doc += body
    if (not params) and (not body):
        doc += "  []\n"

    doc += (
        "responses:\n"
        "  200:\n"
        "    description: OK\n"
        "  400:\n"
        "    description: Bad Request\n"
        "  401:\n"
        "    description: Unauthorized\n"
        "  404:\n"
        "    description: Not Found\n"
        "  500:\n"
        "    description: Server Error\n"
    )
    return doc


def ensure_swagger_docs(app):
    """Aggiunge docstring Swagger minime alle route /api/* prive di doc YAML."""
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/"):
            continue

        view_fn = app.view_functions.get(rule.endpoint)
        if not view_fn:
            continue

        doc = getattr(view_fn, "__doc__", "") or ""
        if "---" in doc:
            continue

        methods = rule.methods or set()
        methods = {m for m in methods if m not in {"HEAD", "OPTIONS"}}
        if not methods:
            continue

        view_fn.__doc__ = _make_min_doc(rule, methods)
