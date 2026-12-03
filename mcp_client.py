"""Клиент подключается к уже запущенному серверу через MCP Streamable HTTP."""
import asyncio

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = "http://127.0.0.1:8765/mcp"


async def call_tool(name, arguments):
    # Таймаут ограничивает всё обращение, включая подключение и initialize.
    async with asyncio.timeout(12):
        async with streamable_http_client(URL) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                reply = await session.call_tool(name, arguments)
    if reply.is_error:
        return {"status": "tool_error", "message": reply.content[0].text}
    return reply.structured_content
