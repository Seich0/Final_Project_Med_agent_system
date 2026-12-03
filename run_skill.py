"""Локальный запуск навыка по выбранному препарату и фрагментам инструкции."""
import argparse
import asyncio
import json
import runpy
from pathlib import Path
from corpus import documents
from mcp_client import URL, call_tool

ROOT = Path(__file__).resolve().parent
SCRIPTS = {
    "find-contraindications": "get_items.py",
    "follow-label-reference": "resolve_reference.py",
}


def run_skill(name, drug, fragment_ids=None, **options):
    if name not in SCRIPTS:
        raise ValueError("Неизвестный навык.")
    rows = documents()
    # При подключении RAG передаются только ID из текущей поисковой выдачи.
    matches = [
        row for row in rows
        if row["number"] == "4" and row["current"] and row["drug"].casefold() == drug.strip().casefold()
        and (fragment_ids is None or row["id"] in fragment_ids)
    ]
    if not matches:
        return {"status": "not_found", "message": "нет в базе"}
    if len(matches) > 1:
        return {"status": "clarify", "fragments": [row["id"] for row in matches]}

    row = matches[0]
    script = ROOT / "skills" / name / "scripts" / SCRIPTS[name]
    result = runpy.run_path(str(script))["run"](row, **options)
    if "tool" in result:
        try:
            return asyncio.run(call_tool(result["tool"], result["arguments"]))
        except (OSError, TimeoutError, ExceptionGroup) as exc:
            return {"status": "connection_error", "message": f"Проверьте MCP-сервер по адресу {URL}.",
                    "error": type(exc).__name__}
    return {**result, "fragment_id": row["id"], "drug": row["drug"],
            "version": row["version"], "section": row["section"], "source_url": row["source_url"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="skill", required=True)
    for name in SCRIPTS:
        command = commands.add_parser(name)
        command.add_argument("drug", help="Название препарата, например Lantus или Humalog")
        command.add_argument("--fragment", action="append", help="Допустимый ID, можно повторить")
        if name == "follow-label-reference":
            choice = command.add_mutually_exclusive_group()
            choice.add_argument("--topic", help="Тема или выдержка из пункта противопоказаний")
            choice.add_argument("--item", type=int, help="Номер пункта в инструкции, начиная с 1")
    args = parser.parse_args()
    options = {"topic": args.topic, "item_number": args.item} if args.skill == "follow-label-reference" else {}
    print(json.dumps(run_skill(args.skill, args.drug, args.fragment, **options),
                     indent=2, ensure_ascii=False))
