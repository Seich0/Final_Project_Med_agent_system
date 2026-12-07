"""Локальный Streamlit-чат. Запуск из этой папки: python -m streamlit run app.py."""
import json

import streamlit as st

import harness as h
import rag
from chat_view import EXAMPLES, diagram

st.set_page_config(page_title="Справочник по инструкциям · DailyMed", layout="wide")
st.markdown("""<style>
.block-container {max-width:1100px;padding-top:2.6rem;padding-bottom:5rem}
h1,h2,h3 {letter-spacing:-.035em;color:#173b38}
[data-testid="stSidebar"] {border-right:1px solid #d7e5df}
[data-testid="stChatMessage"] {border:1px solid #dbe5e1;border-radius:16px;background:white;padding:1.15rem}
[data-testid="stChatInput"] {border:1px solid #9dbbb1;border-radius:14px;box-shadow:0 3px 14px #18382c0c}
.block-container [data-testid="stVerticalBlockBorderWrapper"] {border-color:#dbe5e1!important;border-radius:14px;background:white}
.block-container button[kind="secondary"] {border-color:#cfdfda;color:#204e45;border-radius:9px}
.block-container button[kind="secondary"]:hover {border-color:#498b77;background:#ecf5f1}
.group-title {font-size:1.05rem;font-weight:700;color:#215b50;margin:0 0 .2rem}
.flow {background:white;border:1px solid #cdded7;border-radius:16px;padding:14px 20px 10px}
.flowhead {display:flex;align-items:center;justify-content:space-between;color:#20483f}
.flowhead span {padding:3px 10px;background:#eff5f2;border-radius:20px;font-size:.81rem}
.flowimg {overflow-x:auto}.flowimg img {width:100%;max-width:800px;min-width:520px;display:block;margin:auto}
.flow p {margin:0;border-top:1px solid #e1eae6;padding-top:8px;font-size:.9rem;color:#364f48}
@media(max-width:640px){.flow{padding:10px}.block-container{padding-top:2.25rem}.flowimg img{min-width:480px}}
</style>""",unsafe_allow_html=True)

with st.sidebar:
    st.header("Параметры поиска")
    selected = st.selectbox("Препарат по умолчанию",["Из диалога","Lantus","Humalog"])
    threshold = st.slider("Порог косинусного сходства",0.0,1.0,0.36,0.01)
    k = st.slider("Ближайшие фрагменты",1,12,6)
    st.caption("Параметры применяются к следующему вопросу.")
    with st.expander("Документы в корпусе"):
        st.write("Lantus · v36\n\nLantus · v35 (архив)\n\nHumalog · v87")
        st.caption("Противопоказания, лекарственные взаимодействия и таблицы упаковок. Статус редакций зафиксирован при сборке корпуса.")

st.title("Чат по инструкциям DailyMed")
st.write("Задайте вопрос об инструкции или выберите готовый запрос. Каждый ответ связан с фрагментом конкретной редакции.")
history = st.session_state.setdefault("dialogue",[])
suggestion = None
waiting = bool(history and (history[-1]["pending"] or history[-1]["stop"]=="выберите инструкцию DailyMed"))
for column,(group,examples) in zip(st.columns(3),EXAMPLES.items()):
    with column.container(border=True):
        st.markdown(f'<p class="group-title">{group}</p>',unsafe_allow_html=True)
        for label,question in examples:
            if st.button(label,help=question,use_container_width=True,disabled=waiting):
                suggestion = question

flow = st.empty()
if history and history[-1]["trace"]:
    state = history[-1]
    with st.expander("Посмотреть схему по шагам"):
        index = st.selectbox("Шаг трассы",range(len(state["trace"])),index=len(state["trace"])-1,
            format_func=lambda i: f'{state["trace"][i]["step"]} · {state["trace"][i]["tool"]}',
            key=f'flow-{state["turn"]}-{len(state["trace"])}')
    event = state["trace"][index]
    reason = event["stop"]
    flow.html(diagram(state["trace"],event["step"],event["tool"],reason,reason==h.DONE,
                      reason in ("ожидание разрешения","выберите инструкцию DailyMed")))
else:
    flow.html(diagram())


def process(s, decision=None):
    live = st.empty()
    def preview(state):
        with live.container():
            st.markdown("**Найденные фрагменты**")
            for row in state["rounds"][-1]:
                st.caption(f"{row['id']} · {row['score']:.3f}" + ("" if row["current"] else " · архив"))
    with st.spinner("Проверяю вопрос и ищу основания в инструкции…"):
        def show_step(step,tool):
            flow.html(diagram(s["trace"],step,tool))
        h.run(s,decision,on_search=preview,on_step=show_step)
    live.empty()
    st.rerun()


def answer(s):
    r = s["answer"]
    row = next(r for r in s["hits"] if r["id"]==s["citation"])
    if row.get("label_title"):
        st.caption("Выбранная инструкция DailyMed: "+row["label_title"])
    if row["number"]=="pen-carton":
        st.markdown(f"**Lantus · редакция {r['version']}**")
        versions = sorted({item["version"] for rows in s["rounds"] for item in rows
                           if item["number"]==row["number"] and not item["current"]})
        if versions:
            st.caption("Поиск также нашёл архивную редакцию: "+", ".join(map(str,versions))+".")
    if s["action"]=="find-contraindications" and "items" in r:
        if row.get("otc_warning"):
            st.write("Когда препарат нельзя применять · Do not use")
            st.caption("В выбранной безрецептурной инструкции эти ограничения приведены в предупреждениях.")
        else:
            st.write("Раздел «Противопоказания»")
        if r.get("intro"):
            st.write(r["intro"])
        for i,item in enumerate(r["items"],1):
            st.write(f"{i}. {item}")
    elif s["action"]=="find-contraindications" and r.get("otc_warning"):
        st.write("Ограничения применения по тексту предупреждений")
        st.write(r["text"])
    elif "references" in r and "item" in r:
        # Уже открытый чат может содержать результат прежней версии навыка.
        st.write(r["item"])
        for ref in r["references"]:
            st.write(ref["section"])
    elif s["action"]=="find-drug-interactions":
        st.write("Вещество названо в инструкции" if r["match"]=="direct" else "В инструкции указана только группа")
        st.caption("Проверено вещество: " + r["substance"])
        for quote in r["interaction_quotes"]:
            st.text(quote)
        if r.get("class_source"):
            st.markdown(f"Связь вещества с группой: [{r['class_name']}]({r['class_source']})")
    elif s["action"]=="get_available_strengths":
        st.write("Формы и дозировки выпуска")
        if r["strengths"]:
            st.dataframe([{"Форма":e["form"], "Дозировка":e["value"]+" "+e["unit"]}
                          for e in r["strengths"]], hide_index=True, use_container_width=True)
        else:
            st.write(r["text"])
    elif row["number"]=="administration":
        route, _, details = r["text"].partition("\n\n")
        if route.startswith("Route of administration: "):
            name = route.removeprefix("Route of administration: ")
            label = {"ORAL":"внутрь (ORAL)", "SUBCUTANEOUS":"подкожно (SUBCUTANEOUS)"}.get(name,name)
            st.write("Путь введения по инструкции: "+label)
        else:
            details = r["text"]
        if details:
            with st.expander("Способ применения · исходный текст инструкции",expanded=True):
                st.write(details.replace("\n","  \n"))
    elif "table" in r:
        st.write("Строки исходной таблицы упаковок")
        st.dataframe(r["table"],hide_index=True,use_container_width=True)
        for package in r.get("packages", []):
            if "total_ml" in package:
                st.write(f"NDC {package['ndc']} · {package['count']} × {package['unit_ml']:g} мл = **{package['total_ml']:g} мл в коробке**")
        for note in r["notes"]:
            st.caption(note)
    else:
        st.write(r["text"])
    st.markdown(f"{r['section']} · [DailyMed, редакция {r['version']}]({r['source_url']})")
    with st.popover(f"Фрагмент {r['fragment_id']}"):
        st.write(row["text"])
        st.markdown(f"[Документ DailyMed, редакция {row['version']}]({row['source_url']})")


def evidence(s):
    with st.expander("Найденные фрагменты и оценки"):
        for i, rows in enumerate(s["rounds"],1):
            st.caption(f"Поиск {i} · порог {s['threshold']:.2f} · до {s['k']} результатов")
            for r in rows:
                if not r["current"]:
                    status = "архив"
                elif not r["close"]:
                    status = "ниже порога"
                elif not h.matches_section(s, r):
                    status = "другой раздел"
                elif s.get("requested_version") is not None and r["version"] != s["requested_version"]:
                    status = "другая редакция"
                else:
                    status = "допущен"
                st.markdown(f"**{r['section']}** · {r['score']:.3f} · {status}")
                st.caption(f"{r['id']} · {r['source']} · редакция {r['version']}")
                st.write(r["text"])


for s in history:
    with st.chat_message("user"):
        st.write(s.get("display_question",s["q"]))
    with st.chat_message("assistant"):
        last = s["trace"][-1]
        if s["stop"]==h.DONE:
            answer(s)
        elif s["stop"]==rag.NO:
            st.write(rag.NO)
        elif s["stop"]=="вне области справочника":
            st.info("Чат отвечает на справочные вопросы по инструкции к препарату. Например: в каких дозировках он выпускается, как хранится и с чем взаимодействует.")
        elif s["stop"]=="выберите инструкцию DailyMed":
            records = {r["set_id"]:r for r in s["options"]}
            choice = st.selectbox("Выберите конкретную инструкцию DailyMed", list(records),
                format_func=lambda key: f"{records[key]['title']} · v{records[key]['version']} · {key[:8]}",
                key="label"+s["turn"])
            cols = st.columns(2)
            if cols[0].button("Открыть выбранную инструкцию",key="open"+s["turn"]):
                h.select_label(s,choice)
                process(s)
            if cols[1].button("Отмена",key="cancel"+s["turn"]):
                h.select_label(s,None)
                process(s)
        elif s["pending"]:
            tool,args = s["pending"]
            if tool=="lookup_dailymed":
                st.info(f"Локального основания недостаточно. Найти инструкцию {args['drug']} в каталоге DailyMed?")
            elif tool == "fetch_dailymed":
                st.info(f"Разрешить чтение DailyMed для {args['drug']} (раздел {args['section']})?")
            else:
                st.info(f"Разрешить {tool}?")
            cols = st.columns(2)
            if cols[0].button("Разрешить один раз",key="yes"+s["turn"]):
                process(s,True)
            if cols[1].button("Отклонить",key="no"+s["turn"]):
                process(s,False)
        else:
            st.info(s["stop"])
            if s["stop"].startswith("ошибка на шаге"):
                if last["tool"] in ("search","choose","compose"):
                    st.caption(f"Проверьте Local Server в LM Studio ({rag.API}) и идентификаторы моделей в README.")
                elif last["tool"] in ("get_available_strengths","get_package_info","read_interactions"):
                    st.caption("Проверьте отдельный терминал MCP-сервера: python mcp_server.py.")
                elif last["tool"] in ("fetch_dailymed","lookup_dailymed","read_dailymed"):
                    st.caption("Проверьте доступ к DailyMed. Разрешение действует на одно внешнее чтение.")
        location = f"Шаг {last['step']} · {last['tool']}"
        if s["stop"]==h.DONE:
            st.caption(f"{location} · {s['stop']}")
        else:
            paused = s["pending"] or s["stop"]=="выберите инструкцию DailyMed"
            st.warning(f"**{'Ожидание' if paused else 'Остановка'}** · {location}  \nПричина: {s['stop']}")
        if s["rounds"]:
            evidence(s)
        with st.expander("Трасса JSONL"):
            st.code("\n".join(json.dumps(r,ensure_ascii=False) for r in s["trace"]),language="json")
        if s.get("loaded"):
            with st.expander("Инструкция применённого навыка"):
                st.markdown(s["instructions"])

q = st.chat_input("Спросите об инструкции, например о противопоказаниях у apixaban…",max_chars=500,disabled=waiting)
if q or suggestion:
    s = h.continue_dialogue(q or suggestion,history,"" if selected=="Из диалога" else selected,threshold,k)
    history.append(s)
    process(s)
