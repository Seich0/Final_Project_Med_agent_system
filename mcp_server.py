"""Отдельный локальный сервер. Запуск из первого терминала: python mcp_server.py."""
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.tools import Tool
from pydantic import Field

from corpus import documents


def current_fragment(fragment_id):
    return next((r for r in documents() if r["id"] == fragment_id and r["current"]), None)


def source(row):
    return {"fragment_id": row["id"], "drug": row["drug"], "version": row["version"],
            "section": row["section"], "source_url": row["source_url"]}


def get_contraindications(fragment_id: str) -> dict[str, Any]:
    """Вернуть все пункты противопоказаний актуальной инструкции в исходном порядке."""
    row = current_fragment(fragment_id)
    if row is None or row["number"] != "4":
        return {"status": "not_found", "message": "нет в базе"}
    items = [item["text"] for item in row["items"]]
    if not items:
        return {**source(row), "status": "not_found", "message": "В этом фрагменте нет перечня."}
    linked = sum(bool(item["see_also"]) for item in row["items"])
    return {**source(row), "status": "ok", "intro": row["intro"], "count": len(items), "items": items,
            "linked": linked, "coverage_pct": round(100 * linked / len(items), 2), "spl_code": row["code"]}


def resolve_label_reference(fragment_id: str, item_number: Annotated[int, Field(ge=1, strict=True)] | None = None) -> dict[str, Any]:
    """Прочитать раздел по ID или разрешить ссылку из пункта противопоказаний (нумерация с единицы)."""
    row = current_fragment(fragment_id)
    if row is None:
        return {"status": "not_found", "message": "нет в базе"}
    if item_number is None:
        if "table" in row:
            return {**source(row), "status":"ok", "table":row["table"], "notes":row["notes"]}
        return {**source(row), "status":"ok", "text":row["text"], "spl_code":row["code"]}
    if "items" not in row:
        return {**source(row), "status":"not_found", "message":"В разделе нет перечня противопоказаний."}
    if item_number > len(row["items"]):
        return {**source(row), "status": "not_found", "message": "Пункт не найден."}
    item = row["items"][item_number - 1]
    result = {**source(row), "item_number": item_number, "item": item["text"]}
    if not item.get("see_also"):
        return {**result, "status": "no_reference", "message": "В пункте нет ссылки."}
    return {**result, "status": "ok", "references": item["see_also"]}


# Одна схема служит и для tools/list, и для проверки параметров при tools/call.
tools = []
for handler in (get_contraindications, resolve_label_reference):
    tool = Tool.from_function(handler)
    arguments = tool.fn_metadata.arg_model
    arguments.model_config["extra"] = "forbid"
    arguments.model_rebuild(force=True)
    tool.parameters = arguments.model_json_schema()
    tools.append(tool)

server = MCPServer("DailyMed — инструкции к инсулинам", tools=tools)

if __name__ == "__main__":
    server.run(transport="streamable-http", host="127.0.0.1", port=8765)
