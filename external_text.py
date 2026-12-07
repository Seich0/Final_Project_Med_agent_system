"""Общая проверка текстовых данных перед использованием в чате."""
import re


EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")


class ExternalTextError(ValueError):
    """Безопасное для экрана и журнала сообщение без исходного текста."""


def after_external_read(data):
    """Проверяем строки в JSON, включая названия столбцов, и возвращаем исходные данные."""
    if isinstance(data, str):
        if len(data) > 30_000:
            raise ExternalTextError("Текстовое поле источника слишком длинное.")
        if "@" in data and EMAIL.search(data):
            raise ExternalTextError("В данных источника обнаружен адрес электронной почты.")
    elif isinstance(data, dict):
        for key, value in data.items():
            after_external_read(key)
            after_external_read(value)
    elif isinstance(data, list):
        for value in data:
            after_external_read(value)
    return data
