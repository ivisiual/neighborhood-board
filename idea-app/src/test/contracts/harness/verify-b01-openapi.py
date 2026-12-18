"""Compare the four B01 HTTP operations with a dev public-admin group exported as JSON."""
import argparse
import json
from pathlib import Path

import yaml


def resolve(document, node):
    while "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            raise ValueError(f"需要文件内引用 {ref}")
        node = document
        for key in ref[2:].split("/"):
            node = node[key.replace("~1", "/").replace("~0", "~")]
    return node


def schema_signature(document, node):
    """B01 uses plain OpenAPI 3.0 objects, scalars and arrays with local references."""
    node = resolve(document, node)
    signature = {key: node[key] for key in (
        "type", "format", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems",
    ) if key in node}
    if node.get("nullable"):
        signature["nullable"] = True
    if node.get("enum"):
        signature["enum"] = sorted(node["enum"])
    if node.get("items"):
        signature["items"] = schema_signature(document, node["items"])
    if node.get("required"):
        signature["required"] = sorted(node["required"])
    if node.get("properties"):
        signature["properties"] = {
            name: schema_signature(document, value) for name, value in node["properties"].items()
        }
    return signature


def operation_signature(document, path, method):
    route = document["paths"][path]
    operation = route[method]
    fields = {"operationId": operation["operationId"]}
    security = operation.get("security", document.get("security", []))
    fields["security"] = sorted(json.dumps(s, sort_keys=True) for s in security) if security != [{}] else []
    params = {}
    for value in [*route.get("parameters", []), *operation.get("parameters", [])]:
        param = resolve(document, value)
        params[f"{param['in']} {param['name']}"] = (
            param.get("required", False), schema_signature(document, param["schema"])
        )
    fields["parameters"] = params

    def content(container):
        return {
            mime: schema_signature(document, media["schema"])
            for mime, media in container.get("content", {}).items()
        }

    if "requestBody" in operation:
        body = resolve(document, operation["requestBody"])
        fields["requestBody"] = (body.get("required", False), content(body))
    for status, response in operation["responses"].items():
        fields["response " + str(status)] = content(resolve(document, response))
    return fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_json", type=Path, help="Saved /v3/api-docs/public-admin response")
    runtime = json.loads(parser.parse_args().runtime_json.read_text(encoding="utf-8"))
    base = Path(__file__).resolve().parents[1]
    design = yaml.safe_load((base / "openapi/public-admin.yaml").read_text(encoding="utf-8"))
    if not runtime["openapi"].startswith("3.0.") or any(p.startswith("/internal/") for p in runtime["paths"]):
        raise SystemExit("B01 公开组应为 OpenAPI 3.0，且仅包含公开业务或探针路径")
    differences = []
    required_ops = [(p, m) for p, route in design["paths"].items() for m, op in route.items()
                    if isinstance(op, dict) and op.get("x-stage") == "B01"]
    for path, method in required_ops:
        try:
            expected = operation_signature(design, path, method)
            actual = operation_signature(runtime, path, method)
            for field in expected.keys() | actual.keys():
                if expected.get(field) != actual.get(field):
                    differences.append(f"{method.upper()} {path} / {field}")
        except (KeyError, ValueError) as error:
            differences.append(f"{method.upper()} {path} 缺失或无法解析 {error}")
    scheme = runtime.get("components", {}).get("securitySchemes", {}).get("MemberBearer", {})
    if (scheme.get("type"), scheme.get("scheme", "").lower()) != ("http", "bearer"):
        differences.append("MemberBearer 应为 HTTP Bearer")
    if differences:
        raise SystemExit("B01 文档与设计差异\n" + "\n".join(sorted(differences)))
    print(f"B01 运行时契约匹配，共 {len(required_ops)} 项操作")


if __name__ == "__main__":
    main()
