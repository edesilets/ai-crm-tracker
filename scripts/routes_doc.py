"""Write documentation/routes.md: every API route, built from the apps' OpenAPI specs.

The file holds the same information as the /docs pages (http://<host>:8001/docs and
:8002/docs): each endpoint's method, path, summary, description, login rule,
parameters, request body and responses, plus every request and response shape.

Run it after any change to a route, a parameter or a schema, and commit the result:

    python scripts/routes_doc.py            # rewrite documentation/routes.md
    python scripts/routes_doc.py --check    # exit 1 if the file is out of date

It needs both services' Python packages installed (no database, Redis or Docker):

    pip install -r services/crm/requirements.txt -r services/tracking/requirements.txt
"""

import argparse
import difflib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "documentation" / "routes.md"

# Both services name their package `app`, so each spec is read in its own process.
# The URLs are placeholders: building the spec never connects to anything.
SERVICES = [
    {
        "key": "crm",
        "name": "CRM",
        "dir": ROOT / "services" / "crm",
        "url": "http://127.0.0.1:8001",
        "env": {"DATABASE_URL": "postgresql+psycopg://docs:docs@localhost/docs"},
    },
    {
        "key": "tracking",
        "name": "Tracking",
        "dir": ROOT / "services" / "tracking",
        "url": "http://127.0.0.1:8002",
        "env": {
            "DATABASE_URL": "postgresql+psycopg://docs:docs@localhost/docs",
            "REDIS_URL": "redis://localhost:6379/0",
        },
    },
]

METHODS = ["get", "post", "put", "patch", "delete", "head", "options"]
CONSTRAINTS = [
    ("minLength", "min length"),
    ("maxLength", "max length"),
    ("minimum", "≥"),
    ("exclusiveMinimum", ">"),
    ("maximum", "≤"),
    ("exclusiveMaximum", "<"),
    ("minItems", "min items"),
    ("maxItems", "max items"),
    ("pattern", "pattern"),
]


def load_spec(service: dict) -> dict:
    env = {**os.environ, **service["env"], "PYTHONDONTWRITEBYTECODE": "1"}
    code = "import json; from app.main import app; print(json.dumps(app.openapi()))"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=service["dir"],
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"Could not load the {service['name']} app:\n{result.stderr}")
    return json.loads(result.stdout)


def cell(text) -> str:
    """Make text safe for one Markdown table cell."""
    if text is None or text == "":
        return ""
    return " ".join(str(text).replace("|", "\\|").split())


def code(value) -> str:
    text = json.dumps(value) if not isinstance(value, str) else value
    return "`" + text.replace("|", "\\|") + "`"


class Renderer:
    def __init__(self, service: dict, spec: dict):
        self.service = service
        self.spec = spec
        self.schemas = spec.get("components", {}).get("schemas", {})

    def anchor(self, name: str) -> str:
        return f"{self.service['key']}-schema-{name.lower()}"

    def schema_link(self, name: str) -> str:
        return f"[{name}](#{self.anchor(name)})"

    def type_of(self, schema: dict) -> str:
        """Short, readable type, with links to named schemas."""
        if not schema:
            return "any"
        if "$ref" in schema:
            return self.schema_link(schema["$ref"].rsplit("/", 1)[-1])
        for key in ("anyOf", "oneOf"):
            if key in schema:
                parts = [self.type_of(s) for s in schema[key]]
                nullable = "null" in parts
                parts = [p for p in parts if p != "null"]
                text = " or ".join(dict.fromkeys(parts))
                return f"{text} (nullable)" if nullable else text
        if "allOf" in schema:
            return " and ".join(self.type_of(s) for s in schema["allOf"])
        if "const" in schema:
            return code(schema["const"])
        if "enum" in schema:
            return "one of " + ", ".join(code(v) for v in schema["enum"])
        kind = schema.get("type")
        if isinstance(kind, list):
            return " or ".join(kind)
        if kind == "array":
            return f"array of {self.type_of(schema.get('items', {}))}"
        if kind == "object" and "additionalProperties" in schema:
            extra = schema["additionalProperties"]
            value = self.type_of(extra) if isinstance(extra, dict) else "any"
            return f"object (string → {value})"
        if kind == "string" and schema.get("format") == "binary":
            return "file"
        if kind and schema.get("format"):
            return f"{kind} ({schema['format']})"
        return kind or "any"

    def notes(self, schema: dict, description: str | None = None) -> str:
        """Description, default and limits for a field or parameter."""
        parts = []
        text = description or schema.get("description")
        if text:
            parts.append(cell(text))
        rules = []
        for target in [schema, *schema.get("anyOf", []), *schema.get("oneOf", [])]:
            for key, label in CONSTRAINTS:
                if key in target:
                    rules.append(f"{label} {code(target[key])}")
        if rules:
            parts.append(", ".join(dict.fromkeys(rules)))
        if "default" in schema:
            parts.append(f"Default {code(schema['default'])}")
        parts = [p[:1].upper() + p[1:] for p in parts]
        return ". ".join(p.rstrip(".") for p in parts) + ("." if parts else "")

    def body_line(self, content: dict) -> list[str]:
        lines = []
        for media, item in content.items():
            schema = item.get("schema", {})
            lines.append(f"`{media}`: {self.type_of(schema)}")
        return lines

    def operation(self, method: str, path: str, op: dict) -> list[str]:
        title = op.get("summary") or op.get("operationId")
        out = [f"#### `{method.upper()} {path}`", "", f"**{title}**", ""]
        if op.get("deprecated"):
            out += ["> Deprecated.", ""]
        if op.get("description"):
            out += [op["description"].strip(), ""]
        login = "Bearer token" if op.get("security") else "None (open)"
        out += [f"Login: {login}", ""]

        params = op.get("parameters", [])
        if params:
            out += [
                "| Parameter | In | Type | Required | Notes |",
                "| --- | --- | --- | --- | --- |",
            ]
            for p in params:
                schema = p.get("schema", {})
                out.append(
                    f"| `{p['name']}` | {p['in']} | {self.type_of(schema)} | "
                    f"{'yes' if p.get('required') else 'no'} | "
                    f"{self.notes(schema, p.get('description'))} |"
                )
            out.append("")

        body = op.get("requestBody")
        if body:
            need = "required" if body.get("required") else "optional"
            lines = self.body_line(body.get("content", {}))
            out += [f"Request body ({need}): " + "; ".join(lines), ""]

        out += ["| Status | Meaning | Body |", "| --- | --- | --- |"]
        for status, resp in op.get("responses", {}).items():
            body = "; ".join(self.body_line(resp.get("content", {}))) or "none"
            out.append(f"| {status} | {cell(resp.get('description'))} | {body} |")
        out.append("")
        return out

    def schema(self, name: str, schema: dict) -> list[str]:
        out = [f'<a id="{self.anchor(name)}"></a>', "", f"#### {name}", ""]
        if schema.get("description"):
            out += [schema["description"].strip(), ""]
        if "enum" in schema:
            values = ", ".join(code(v) for v in schema["enum"])
            out += [f"{schema.get('type', 'value').capitalize()}, one of: {values}", ""]
            return out
        props = schema.get("properties")
        if not props:
            out += [f"Type: {self.type_of(schema)}", ""]
            return out
        required = set(schema.get("required", []))
        out += ["| Field | Type | Required | Notes |", "| --- | --- | --- | --- |"]
        for field, sub in props.items():
            out.append(
                f"| `{field}` | {self.type_of(sub)} | "
                f"{'yes' if field in required else 'no'} | {self.notes(sub)} |"
            )
        out.append("")
        return out

    def render(self) -> list[str]:
        info = self.spec.get("info", {})
        name, url = self.service["name"], self.service["url"]
        out = [f"## {name} API", ""]
        out += [
            f"{info.get('title', name)}, version {info.get('version', '')}. "
            f"Base URL by default: `{url}` (interactive docs at `{url}/docs`).",
            "",
        ]
        if info.get("description"):
            out += [info["description"].strip(), ""]

        # Group operations by their first tag, keeping the order the app declares.
        groups: dict[str, list] = {}
        for path, item in self.spec.get("paths", {}).items():
            for method in METHODS:
                if method in item:
                    op = item[method]
                    tag = (op.get("tags") or ["other"])[0]
                    groups.setdefault(tag, []).append((method, path, op))

        count = sum(len(ops) for ops in groups.values())
        out += [f"### {name} endpoints at a glance ({count})", ""]
        out += ["| Method | Path | Summary | Login |", "| --- | --- | --- | --- |"]
        for ops in groups.values():
            for method, path, op in ops:
                login = "yes" if op.get("security") else "no"
                out.append(
                    f"| {method.upper()} | `{path}` | {cell(op.get('summary'))} | "
                    f"{login} |"
                )
        out.append("")

        for tag, ops in groups.items():
            out += [f"### {name}: {tag}", ""]
            for method, path, op in ops:
                out += self.operation(method, path, op)

        if self.schemas:
            out += [f"### {name} schemas", ""]
            out += [
                "Request and response shapes used above, in alphabetical order.",
                "",
            ]
            for schema_name in sorted(self.schemas, key=str.lower):
                out += self.schema(schema_name, self.schemas[schema_name])
        return out


def build() -> str:
    out = [
        "# API routes",
        "",
        "<!-- Generated by scripts/routes_doc.py from the apps' OpenAPI specs. "
        "Do not edit by hand. -->",
        "",
        "Every endpoint of both apps, with the same information as their `/docs` "
        "pages. This file is generated from the code: after changing a route, a "
        "parameter or a request or response shape, run `python scripts/routes_doc.py` "
        "and commit the result. `python scripts/routes_doc.py --check` fails when the "
        "file is out of date.",
        "",
        "Login: endpoints marked **Bearer token** need "
        "`Authorization: Bearer <token>`, using the token from the CRM's "
        "`POST /auth/login`. The same token works on both apps.",
        "",
        "Contents:",
        "",
    ]
    rendered = []
    for service in SERVICES:
        renderer = Renderer(service, load_spec(service))
        out.append(f"- [{service['name']} API](#{service['name'].lower()}-api)")
        rendered += renderer.render()
    out.append("")
    text = "\n".join(out + rendered)
    return text.rstrip("\n") + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="don't write; exit 1 if documentation/routes.md is out of date",
    )
    args = parser.parse_args()

    text = build()
    current = OUTPUT.read_text() if OUTPUT.exists() else ""
    if args.check:
        if current == text:
            print(f"{OUTPUT.relative_to(ROOT)} is up to date.")
            return
        diff = difflib.unified_diff(
            current.splitlines(),
            text.splitlines(),
            "committed",
            "generated",
            lineterm="",
        )
        print("\n".join(list(diff)[:60]))
        sys.exit(
            f"\n{OUTPUT.relative_to(ROOT)} is out of date. "
            "Run `python scripts/routes_doc.py` and commit the result."
        )
    OUTPUT.write_text(text)
    print(f"Wrote {OUTPUT.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
