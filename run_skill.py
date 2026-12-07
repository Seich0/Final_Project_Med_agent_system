"""Локальный запуск навыка по выбранному препарату и фрагментам инструкции."""
import argparse
import json
import runpy
from pathlib import Path
from corpus import documents, source
from dailymed import imported_for

ROOT = Path(__file__).resolve().parent
SCRIPTS = {
    "find-contraindications": "get_items.py",
    "find-drug-interactions": "find_interaction.py",
}


def run_skill(name, drug, fragment_ids=None, **options):
    if name not in SCRIPTS:
        raise ValueError("Неизвестный навык.")
    rows = documents() + imported_for(drug)
    # При подключении RAG передаются только ID из текущей поисковой выдачи.
    matches = []
    for row in rows:
        if not row["current"] or row["drug"].casefold() != drug.strip().casefold():
            continue
        if fragment_ids is not None and row["id"] not in fragment_ids:
            continue
        if name == "find-drug-interactions":
            suitable = row["number"] == "7" and row.get("blocks")
        else:
            suitable = row["number"] == "4" and "items" in row or row.get("for_contraindications")
        if suitable:
            matches.append(row)
    if not matches:
        return {"status": "not_found", "message": "нет в базе"}
    if len(matches) > 1:
        return {"status": "clarify", "fragments": [row["id"] for row in matches]}

    row = matches[0]
    script = ROOT / "skills" / name / "scripts" / SCRIPTS[name]
    result = runpy.run_path(str(script))["run"](row, **options)
    return {**result, **source(row)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="skill", required=True)
    for name in SCRIPTS:
        command = commands.add_parser(name)
        command.add_argument("drug", help="Название препарата, например Lantus или Humalog")
        command.add_argument("--fragment", action="append", help="Допустимый ID, можно повторить")
        if name == "find-drug-interactions":
            command.add_argument("--partner", required=True, help="Второе вещество")
    args = parser.parse_args()
    options = {"partner": args.partner} if args.skill == "find-drug-interactions" else {}
    print(json.dumps(run_skill(args.skill, args.drug, args.fragment, **options),
                     indent=2, ensure_ascii=False))
