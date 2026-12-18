"""Compare the B03 HTTP contract with a previously exported public-admin group, offline."""
import argparse
import json
from pathlib import Path
import sys
from urllib.parse import unquote

import yaml


DEFAULT_DESIGN = Path(__file__).resolve().parents[1] / "openapi" / "public-admin.yaml"
METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "trace"}
SCHEMA_ATTRIBUTES = (
    "type", "format", "minimum", "maximum", "minLength", "maxLength", "pattern",
    "minItems", "maxItems", "minProperties", "maxProperties", "multipleOf", "default",
)
MISSING = object()


def resolve(doc, node, ancestors=frozenset()):
    """Follow local JSON pointers. Descriptions and examples play no role in compatibility."""
    while "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/") or ref in ancestors:
            raise ValueError(f"unsupported or recursive reference {ref}")
        ancestors = ancestors | {ref}
        node = doc
        for part in unquote(ref[2:]).split("/"):
            node = node[part.replace("~1", "/").replace("~0", "~")]
    return node, ancestors


def ordered(values):
    return sorted(values, key=lambda value: json.dumps(value, sort_keys=True, ensure_ascii=False))


def schema(doc, node, ancestors=frozenset()):
    node, ancestors = resolve(doc, node, ancestors)
    shape = {key: node[key] for key in SCHEMA_ATTRIBUTES if key in node}
    for key in ("nullable", "uniqueItems", "readOnly", "writeOnly", "exclusiveMinimum", "exclusiveMaximum"):
        if node.get(key):
            shape[key] = node[key]
    if "enum" in node:
        shape["enum"] = ordered(node["enum"])
    if node.get("required"):
        shape["required"] = sorted(node["required"])
    if node.get("properties"):
        shape["properties"] = {
            name: schema(doc, prop, ancestors) for name, prop in node["properties"].items()
        }
    if "items" in node:
        shape["items"] = schema(doc, node["items"], ancestors)
    additional = node.get("additionalProperties", True)
    if additional is not True:
        shape["additionalProperties"] = schema(doc, additional, ancestors) if isinstance(additional, dict) else additional
    for key in ("allOf", "anyOf", "oneOf"):
        if key in node:
            variants = [schema(doc, variant, ancestors) for variant in node[key]]
            # The enclosing object schema already constrains every alternative to objects.
            if shape.get("type") == "object" and not shape.get("nullable"):
                for variant in variants:
                    if variant.get("type") == "object":
                        del variant["type"]
            shape[key] = ordered(variants)
    if "not" in node:
        shape["not"] = schema(doc, node["not"], ancestors)
    return shape


def content(doc, operation_or_response):
    return {media_type.lower(): schema(doc, media["schema"]) if "schema" in media else None
            for media_type, media in operation_or_response.get("content", {}).items()}


def parameter(doc, raw):
    node, _ = resolve(doc, raw)
    result = {"required": node.get("required", False)}
    if "schema" in node:
        result["schema"] = schema(doc, node["schema"])
    if "content" in node:
        result["content"] = content(doc, node)
    return result


def security(doc, operation):
    # An empty alternative means anonymous access. Keep it when authentication is optional.
    groups = operation.get("security", doc.get("security", []))
    if groups == [{}]:
        return []
    return ordered({name: sorted(scopes) for name, scopes in group.items()} for group in groups)


def operation_shape(doc, path, method):
    item, _ = resolve(doc, doc["paths"][path])
    op = item[method]
    shape = {"operationId": op.get("operationId"), "security": security(doc, op), "parameters": {}, "responses": {}}
    for raw in item.get("parameters", []) + op.get("parameters", []):
        par, _ = resolve(doc, raw)
        name = par["name"].lower() if par["in"] == "header" else par["name"]
        shape["parameters"][f"{par['in']} {name}"] = parameter(doc, par)
    if "requestBody" in op:
        body, _ = resolve(doc, op["requestBody"])
        shape["requestBody"] = {"required": body.get("required", False), "content": content(doc, body)}
    for status, raw in op["responses"].items():
        response, _ = resolve(doc, raw)
        shape["responses"][str(status)] = {
            "content": content(doc, response),
            "headers": {key.lower(): parameter(doc, header) for key, header in response.get("headers", {}).items()},
        }
    return shape


def differing_fields(expected, actual, path=""):
    if expected is MISSING or actual is MISSING:
        return [f"{path}: {'unexpected' if expected is MISSING else 'missing'}"]
    if isinstance(expected, dict) and isinstance(actual, dict):
        result = []
        for key in sorted(set(expected) | set(actual)):
            location = f"{path}.{key}" if path else key
            result.extend(differing_fields(expected.get(key, MISSING), actual.get(key, MISSING), location))
        return result
    if expected != actual:
        return [f"{path}: expected {json.dumps(expected, ensure_ascii=False)}, got {json.dumps(actual, ensure_ascii=False)}"]
    return []


def referenced_schemes(doc, names):
    schemes = {}
    for name in names:
        node = doc.get("components", {}).get("securitySchemes", {}).get(name)
        if node is not None:
            node, _ = resolve(doc, node)
            definition = {key: node[key] for key in ("type", "scheme", "in", "name", "flows", "openIdConnectUrl") if key in node}
            if "scheme" in definition:
                definition["scheme"] = definition["scheme"].lower()
            if definition.get("in") == "header":
                definition["name"] = definition["name"].lower()
            schemes[name] = definition
    return schemes


def compare(design, runtime):
    selected = [(p, m) for p, item in design["paths"].items() for m, op in item.items()
                if m in METHODS and op.get("x-stage") == "B03"]
    if len(selected) != 38:
        raise ValueError(f"expected 38 B03 operations in design, found {len(selected)}")
    global_issues = []
    if not runtime.get("openapi", "").startswith("3.0."):
        global_issues.append("runtime.openapi: expected 3.0.x")
    if any(p.startswith("/internal/") for p in runtime["paths"]):
        global_issues.append("runtime.paths: public group includes internal paths")
    names = {scheme for p, m in selected for alt in security(design, design["paths"][p][m]) for scheme in alt}
    global_issues += differing_fields(referenced_schemes(design, names), referenced_schemes(runtime, names), "securitySchemes")
    missing, mismatches = [], {}
    for path, method in selected:
        label = f"{method.upper()} {path}"
        if path not in runtime["paths"] or method not in resolve(runtime, runtime["paths"][path])[0]:
            missing.append(label)
            continue
        shape = operation_shape(design, path, method)
        try:
            differences = differing_fields(shape, operation_shape(runtime, path, method))
        except (KeyError, TypeError, ValueError) as error:
            differences = [f"invalid runtime operation: {error}"]
        if differences:
            mismatches[label] = differences
    found = len(selected) - len(missing)
    return {"expected": len(selected), "found": found, "matching": found - len(mismatches),
            "globalIssues": global_issues, "missing": missing, "mismatches": mismatches}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_json", type=Path)
    parser.add_argument("--design", type=Path, default=DEFAULT_DESIGN)
    parser.add_argument("--json", action="store_true", help="show all differences as machine-readable JSON")
    args = parser.parse_args()
    try:
        design = yaml.safe_load(args.design.read_text(encoding="utf-8"))
        runtime = json.loads(args.runtime_json.read_text(encoding="utf-8"))
        result = compare(design, runtime)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as error:
        parser.exit(2, f"Invalid input: {error}\n")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"B03: expected {result['expected']}, found {result['found']}, matching {result['matching']}")
        for issue in result["globalIssues"]:
            print(f"  {issue}")
        for missing in result["missing"]:
            print(f"  MISSING {missing}")
        for label, issues in result["mismatches"].items():
            print(f"  DIFFERENT {label} ({len(issues)} fields)")
            for issue in issues[:6]:
                print(f"    {issue}")
            if len(issues) > 6:
                print("    … see --json")
    return int(bool(result["globalIssues"] or result["missing"] or result["mismatches"]))


if __name__ == "__main__":
    sys.exit(main())
