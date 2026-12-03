"""Локальный Streamlit-чат. Запуск из этой папки: python -m streamlit run app.py."""
import json

import streamlit as st

import harness as h
import rag

st.set_page_config(page_title="Справочник по инструкциям · DailyMed", layout="wide")
st.markdown("""<style>
.block-container {max-width:1060px;padding-top:3rem;padding-bottom:5rem}
h1,h2,h3 {letter-spacing:-.025em}
[data-testid="stChatMessage"] {border:1px solid #dfe7e3;border-radius:12px}
[data-testid="stSidebar"] {border-right:1px solid #d5e0dc}
</style>""",unsafe_allow_html=True)

with st.sidebar:
    st.header("Параметры поиска")
    selected = st.selectbox("Препарат по умолчанию",["Из диалога","Lantus","Humalog"])
    threshold = st.slider("Порог косинусного сходства",0.0,1.0,0.36,0.01)
    k = st.slider("Ближайшие фрагменты",1,12,6)
    st.caption("Параметры применяются к следующему вопросу.")
    with st.expander("Документы в корпусе"):
        st.write("Lantus · v36\n\nLantus · v35 (архив)\n\nHumalog · v87")
        st.caption("Противопоказания, связанные предупреждения и таблицы упаковок. Статус редакций зафиксирован при сборке корпуса.")

st.title("Справочник по инструкциям DailyMed")
st.write("Найдите противопоказания, перейдите к связанному разделу или проверьте код упаковки инсулина по исходной таблице.")
st.caption("Учебный справочник по Lantus и Humalog. Ответы опираются на указанную редакцию инструкции.")
history = st.session_state.setdefault("dialogue",[])
suggestion = None


def process(s, decision=None):
    live = st.empty()
    def preview(state):
        with live.container():
            st.markdown("**Найденные фрагменты**")
            for row in state["rounds"][-1]:
                st.caption(f"{row['id']} · {row['score']:.3f}" + ("" if row["current"] else " · архив"))
    with st.spinner("Проверяю вопрос и ищу основания в инструкции…"):
        h.run(s,decision,on_search=preview)
    live.empty()
    st.rerun()


def answer(s):
    r = s["answer"]
    if s["action"]=="find-contraindications":
        st.write(f"Раздел «Противопоказания» · пунктов: {r['count']}")
        for i,item in enumerate(r["items"],1):
            st.write(f"{i}. {item}")
    elif s["action"]=="follow-label-reference":
        st.write(f"Пункт {r['item_number']} исходного перечня")
        st.write(r["item"])
        for ref in r["references"]:
            st.markdown(f"Связанный раздел **{ref['section']}** · XML-якорь `{ref['anchor']}`")
    elif s["action"]=="coverage":
        st.metric("Пункты с внутренней ссылкой",f"{r['coverage_pct']:g}%")
        st.write(f"Расчёт MCP: {r['linked']} из {r['count']} × 100%.")
    elif s["action"]=="spl-code":
        st.write(f"SPL-код раздела «Противопоказания»: {r['spl_code']}")
    elif "table" in r:
        st.write("Строки исходной таблицы упаковок")
        st.dataframe(r["table"],hide_index=True,use_container_width=True)
        for note in r["notes"]:
            st.caption(note)
    else:
        st.write(r["text"])
    st.markdown(f"{r['section']} · [DailyMed, редакция {r['version']}]({r['source_url']})")
    with st.popover(f"Фрагмент {r['fragment_id']}"):
        row = next(r for r in s["hits"] if r["id"]==s["citation"])
        st.write(row["text"])
        st.markdown(f"[Документ DailyMed, редакция {row['version']}]({row['source_url']})")


def evidence(s):
    with st.expander("Найденные фрагменты и оценки"):
        for i, rows in enumerate(s["rounds"],1):
            st.caption(f"Поиск {i} · порог {s['threshold']:.2f} · до {s['k']} результатов")
            for r in rows:
                status = ("архив" if not r["current"] else "ниже порога" if not r["close"] else
                          "другой раздел" if r["number"]!=s["number"] else "допущен")
                st.markdown(f"**{r['section']}** · {r['score']:.3f} · {status}")
                st.caption(f"{r['id']} · {r['source']} · редакция {r['version']}")
                st.write(r["text"])


if not history:
    col1,col2,col3 = st.columns(3)
    for col,label,q in [(col1,"Противопоказания","Какие противопоказания перечислены у Humalog?"),
                        (col2,"Связанные разделы","Куда ведёт ссылка из второго пункта Lantus?"),
                        (col3,"Таблица упаковок","Покажи таблицу упаковок Lantus с кодами NDC")]:
        if col.button(label,use_container_width=True):
            suggestion = q

for s in history:
    with st.chat_message("user"):
        st.write(s.get("display_question",s["q"]))
    with st.chat_message("assistant"):
        last = s["trace"][-1]
        if s["stop"]==h.DONE:
            answer(s)
        elif s["stop"] in (rag.NO,"вне области справочника"):
            st.write(rag.NO)
        elif s["pending"]:
            tool,args = s["pending"]
            st.info(f"Локального основания недостаточно. Разрешить чтение DailyMed для {args.get('drug','')} "
                    f"(раздел {args.get('section','')})?" if tool=="fetch_dailymed" else f"Разрешить {tool}?")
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
                elif last["tool"] in ("get_contraindications","resolve_label_reference"):
                    st.caption("Проверьте отдельный терминал MCP-сервера: python mcp_server.py.")
                elif last["tool"]=="fetch_dailymed":
                    st.caption("Проверьте доступ к DailyMed. Разрешение действует на одно внешнее чтение.")
        st.caption(f"Шаг {last['step']} · {last['tool']} · {s['stop']}")
        if s["rounds"]:
            evidence(s)
        with st.expander("Трасса JSONL"):
            st.code("\n".join(json.dumps(r,ensure_ascii=False) for r in s["trace"]),language="json")
        if s.get("loaded"):
            with st.expander("Инструкция применённого навыка"):
                st.markdown(s["instructions"])

q = st.chat_input("Вопрос по инструкции или номеру раздела",max_chars=500,
                  disabled=bool(history and history[-1]["pending"]))
if q or suggestion:
    s = h.continue_dialogue(q or suggestion,history,"" if selected=="Из диалога" else selected,threshold,k)
    history.append(s)
    process(s)
