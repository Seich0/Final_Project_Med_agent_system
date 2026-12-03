"""Передаём хосту точный ID найденного фрагмента для чтения на сервере."""


def run(fragment):
    return {"tool": "get_contraindications", "arguments": {"fragment_id": fragment["id"]}}
