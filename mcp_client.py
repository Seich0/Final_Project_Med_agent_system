"""Клиент подключается к уже запущенному серверу через MCP Streamable HTTP."""
import asyncio
import json

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from external_text import after_external_read

URL = "http://127.0.0.1:8765/mcp"


def read_reply(reply):
    if reply.is_error:
        # Подробности ошибки сервера могут содержать исходный текст запроса.
        return {"status": "tool_error", "message": "Сервер MCP вернул ошибку."}
    return after_external_read(reply.structured_content)


async def call_tool(name, arguments):
    # Таймаут ограничивает всё обращение, включая подключение и initialize.
    async with asyncio.timeout(12):
        async with streamable_http_client(URL) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                reply = await session.call_tool(name, arguments)
    return read_reply(reply)


async def read_interactions(fragment_id):
    async with asyncio.timeout(12):
        async with streamable_http_client(URL) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                reply = await session.read_resource("dailymed://interactions/" + fragment_id)
    return after_external_read(json.loads(reply.contents[0].text))
