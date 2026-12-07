"""Проверка через Streamlit: нужен запущенный MCP, LM Studio и доступ к DailyMed."""
import os
import tempfile
from pathlib import Path

from streamlit.testing.v1 import AppTest


def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ["REFERENCE_DATA"] = temp
        ui = AppTest.from_file(str(Path(__file__).with_name("app.py")),default_timeout=180).run()
        def ask(question):
            ui.chat_input[0].set_value(question).run()
            assert not ui.exception, ui.exception.values
            return ui.session_state["dialogue"][-1]

        def click(label):
            next(b for b in ui.button if b.label==label).click().run()
            assert not ui.exception, ui.exception.values
            return ui.session_state["dialogue"][-1]

        for question in ("напиши рецепт бигмака","напиши рецепт бигмака с apixaban"):
            s = ask(question)
            assert s["stop"]=="вне области справочника" and [r["tool"] for r in s["trace"]]==["guard"]
        question = "Какие ограничения у apixaban?"
        s = ask(question)
        assert [r["tool"] for r in s["trace"]]==["guard","search","lookup_dailymed"] and s["pending"]
        assert click("Отклонить")["stop"]=="доступ отклонён"
        ask(question)
        s = click("Разрешить один раз")
        assert s["stop"]=="выберите инструкцию DailyMed" and s["options"]
        s = click("Открыть выбранную инструкцию")
        assert s["stop"]=="ответ подтверждён" and s["loaded"]=="find-contraindications", s["trace"]
        row, answer = s["hits"][0], s["answer"]
        assert row["set_id"]==s["set_id"] and row["id"]==answer["fragment_id"] and answer["count"]>0
        assert "apixaban" in row["label_title"].lower() and len(s["rounds"])==2
        print("Подтверждённый фрагмент:",row["id"],"пунктов:",answer["count"],flush=True)
        again = ask(question)
        assert again["stop"]=="ответ подтверждён" and not any("dailymed" in r["tool"] for r in again["trace"])
        assert again["loaded"]=="find-contraindications" and again["citation"]==s["citation"]
        administration = "расскажи про способ применения apixaban"
        s = ask(administration)
        assert s["number"]=="administration" and s["pending"][0]=="lookup_dailymed"
        click("Разрешить один раз")
        s = click("Открыть выбранную инструкцию")
        assert s["stop"]=="ответ подтверждён" and s["set_id"]==row["set_id"]
        source = next(r for r in s["hits"] if r["id"]==s["citation"])
        assert source["number"]=="administration" and s["answer"]["text"]==source["text"]
        assert ask(administration)["stop"]=="ответ подтверждён"
        s = ask("какие есть дозхировки в apixaban")
        assert s["number"]=="3" and s["pending"]
        click("Разрешить один раз")
        s = click("Открыть выбранную инструкцию")
        assert s["stop"]=="ответ подтверждён" and "STRENGTHS" in s["answer"]["section"].upper()
        s = ask("Какие условия хранения у Lantus?")
        if s["pending"]:
            s = click("Разрешить один раз")
        assert s["stop"]=="ответ подтверждён" and "STORAGE" in s["answer"]["section"].upper()
        personal = ask("Какую дозу apixaban мне принимать?")
        assert personal["stop"]=="вне области справочника" and personal["answer"] is None
        s = ask("напиши рецепт бигмака")
        assert [r["tool"] for r in s["trace"]]==["guard"] and s["answer"] is None
        print("Пройдены отказ вне темы, разрешение, выбор инструкции, MCP и повторный RAG-поиск.")


if __name__=="__main__":
    main()
