"""Отдельный локальный сервер. Запуск из первого терминала: python mcp_server.py."""
import re
import json
from decimal import Decimal
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.tools import Tool

from corpus import documents, source
from dailymed import imported


def current_fragment(fragment_id):
    if fragment_id.startswith("dm-"):
        return imported(fragment_id)
    return next((r for r in documents() if r["id"] == fragment_id and r["current"]), None)


STRENGTH = re.compile(
    r"^(?:injection:\s*)?(\d+(?:\.\d+)?)\s*(units/mL|mg/mL|mcg/mL|mg|mcg|g|%)"
    r"(?=$|[\s,;(])(?!\s*(?:/|per\b))", re.I
)


def get_available_strengths(fragment_id: str, form: Literal["all", "tablet", "suspension", "injection"] = "all") -> dict[str, Any]:
    """Формы и дозировки выпуска из раздела 3 выбранной редакции."""
    row = current_fragment(fragment_id)
    if row is None or row["number"] != "3":
        return {"status": "not_found"}
    strengths = []
    for line in row["text"].splitlines():
        # Количество таблеток в пакете и объём флакона не являются дозировкой выпуска.
        description = line.lower()
        if "suspension" in description:
            kind = "suspension"
            label = "Порошок для суспензии" if "powder" in description else "Для суспензии"
            if "tablet" in description:
                label = "Таблетка для суспензии"
        elif "tablet" in description:
            kind, label = "tablet", "Таблетка"
        elif "injection" in description:
            kind, label = "injection", "Раствор для инъекций" if "solution" in description else "Инъекционная форма"
        else:
            continue
        if form not in ("all", kind):
            continue
        # Читаем явно указанную дозировку в начале строки. Дальше могут идти
        # другие числа: объём флакона, количество таблеток и маркировка.
        match = STRENGTH.match(line.lstrip("• ").strip())
        if match:
            strengths.append({"form": label, "value": match[1], "unit": match[2], "source_line": line})
    if not strengths and form != "all":
        return {"status": "not_found"}
    return {**source(row), "status": "ok", "strengths": strengths, "text": row["text"]}


def get_package_info(fragment_id: str, package: Literal["all", "pen", "vial", "cartridge"] = "all") -> dict[str, Any]:
    """Строки таблицы упаковок и общий объём каждой коробки, если известны оба множителя."""
    row = current_fragment(fragment_id)
    if row is None or not row.get("table"):
        return {"status": "not_found"}
    table, packages = [], []
    for entry in row["table"]:
        description = next(iter(entry.values()))
        if package != "all" and package not in description.lower():
            continue
        columns = {key.lower(): value for key, value in entry.items()}
        volume = re.search(r"\b(\d+(?:\.\d+)?)\s*mL\b", columns.get("total volume", description), re.I)
        count = re.fullmatch(r"(\d+)\s+(?:pens?|vials?|cartridges?)(?: per carton)?", columns.get("package size", "").strip(), re.I)
        info = {"ndc": next((v for k,v in columns.items() if k.startswith("ndc")), None)}
        if count:
            info["count"] = int(count[1])
        if volume and count:
            info["unit_ml"] = float(volume[1])
            info["total_ml"] = float(Decimal(volume[1]) * int(count[1]))
        packages.append(info)
        table.append(entry)
    if not table:
        return {"status": "not_found"}
    return {**source(row), "status": "ok", "table": table, "packages": packages, "notes": row["notes"]}


# Одна схема служит и для tools/list, и для проверки параметров при tools/call.
tools = []
for handler in (get_available_strengths, get_package_info):
    tool = Tool.from_function(handler)
    arguments = tool.fn_metadata.arg_model
    arguments.model_config["extra"] = "forbid"
    arguments.model_rebuild(force=True)
    tool.parameters = arguments.model_json_schema()
    tools.append(tool)

server = MCPServer("DailyMed — формы выпуска и упаковки", tools=tools)


@server.resource("dailymed://interactions/{fragment_id}", mime_type="application/json")
def interaction_resource(fragment_id: str) -> str:
    """Ресурс возвращает текст и строки раздела 7 одной текущей редакции."""
    row = current_fragment(fragment_id)
    if not row or row.get("number") != "7" or not row.get("blocks"):
        return json.dumps({"status":"not_found"})
    return json.dumps({"fragment_id":row["id"], "blocks":row["blocks"]}, ensure_ascii=False)

if __name__ == "__main__":
    server.run(transport="streamable-http", host="127.0.0.1", port=8765)
