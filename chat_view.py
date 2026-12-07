"""Готовые вопросы и схема, которую интерфейс заполняет по трассе harness."""
from html import escape
from urllib.parse import quote


EXAMPLES = {
    "RAG": [
        ("Сравнить редакции Lantus", "Как указано название препарата на коробке шприц-ручки Lantus в действующей редакции?"),
        ("Найти раздел Humalog", "Что сказано в разделе 5.5 инструкции Humalog?"),
    ],
    "Навыки": [
        ("Извлечь противопоказания", "Какие противопоказания перечислены у Humalog?"),
        ("Проверить взаимодействие", "Что в инструкции Humalog сказано о взаимодействии с флуоксетином?"),
    ],
    "MCP": [
        ("Формы и дозировки", "В каких дозировках выпускается apixaban?"),
        ("Объём и код упаковки", "Какой код NDC у шприц-ручек Lantus и сколько мл в коробке?"),
    ],
}

# Положение узлов и соответствующие им реальные имена инструментов в трассе.
STAGES = [
    (20, 16, "Граница вопроса", "guard"),
    (210, 16, "Поиск RAG", "search"),
    (400, 16, "Каталог навыков", "scan catalog"),
    (590, 16, "Выбор действия", "choose"),
    (210, 92, "DailyMed", "fetch_dailymed lookup_dailymed select_label read_dailymed"),
    (590, 92, "Навык и скрипт", "read_skill run_script"),
    (400, 166, "Локальный MCP", "get_available_strengths get_package_info read_interactions"),
    (210, 166, "Сборка текста", "compose"),
    (20, 166, "Проверка ссылки", "check_citations"),
]


def diagram(trace=(), step=0, tool="", reason="", done=False, paused=False):
    visited = {row["tool"] for row in trace if row["step"] < step}
    lines = ["M180 39 H210", "M370 39 H400", "M560 39 H590",
             "M265 62 V92", "M315 92 V62", "M670 62 V92",
             "M590 115 H506 V166", "M614 62 V76 H471 V166",
             "M400 189 H370", "M210 189 H180", "M471 212 V228 H100 V212"]
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="770" height="242" viewBox="0 0 770 242">',
           '<defs><marker id="arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5L0 7Z" fill="#778b99"/></marker></defs>']
    for path in lines:
        svg.append(f'<path d="{path}" fill="none" stroke="#91a2ae" stroke-width="1.6" marker-end="url(#arrow)"/>')
    for x,y,title,tools in STAGES:
        names = tools.split()
        bg,stroke,fg = "#f4f7f9","#c8d3da","#4b6372"
        if visited.intersection(names):
            bg,stroke,fg = "#e4f2ee","#83b6a8","#18584c"
        active = tool in names
        if active:
            if not reason or done:
                bg,stroke,fg = "#15584f","#15584f","white"
            elif paused:
                bg,stroke,fg = "#fff1ce","#a56610","#784b09"
            else:
                bg,stroke,fg = "#fde8e5","#b34e42","#81352e"
        svg.extend([f'<rect x="{x}" y="{y}" width="160" height="46" rx="12" fill="{bg}" stroke="{stroke}" stroke-width="{2.7 if active else 1.3}"/>',
                    f'<text x="{x+80}" y="{y+28}" text-anchor="middle" fill="{fg}" font-family="Segoe UI, sans-serif" font-size="15" font-weight="600">{title}</text>'])
    image = quote("".join(svg)+"</svg>", safe="")
    if not tool:
        status = "Готов к вопросу"
    elif not reason:
        status = "Выполняется"
    elif done:
        status = "Завершено"
    elif paused:
        status = "Ожидание"
    else:
        status = "Остановка"
    detail = f"Шаг {step} · {tool}" if tool else "Этапы подсвечиваются по мере выполнения"
    if reason:
        detail += " · " + reason
    return (f'<div class="flow"><div class="flowhead"><strong>Цикл harness</strong><span>{status}</span></div>'
            f'<div class="flowimg"><img src="data:image/svg+xml,{image}" alt="Схема этапов harness. {escape(detail,quote=True)}"/></div>'
            f'<p aria-live="polite">{escape(detail)}</p></div>')
