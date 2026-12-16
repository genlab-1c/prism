"""Пакетная обработка запросов метаданных PRISM-1.1."""

import time

from ..types import ChatMessage, ToolCall
from .batch import BATCH, BatchResult, _normalize
from .loader import AgenticContextLoader, ContextResult


class BatchContextLoader(AgenticContextLoader):
    def _tools(self):
        return self.provider.research_tools(self.max_objects)

    def _turn(
        self,
        calls: list[ToolCall],
        messages: list[ChatMessage],
        res: ContextResult,
        collected: list[str],
    ) -> str:
        # При параллельных вызовах сначала обрабатываем весь ход. Ошибку
        # в любом пакете можно исправить, даже если другой запросил завершение.
        finish = failed = False
        for tc in calls:
            args = tc.arguments
            res.tool_calls += 1
            self._emit("tool", iteration=res.iterations, name=tc.name, object="")
            event = dict(iteration=res.iterations, kind="tool", name=tc.name, arguments=args)
            res.trace.append(event)
            if tc.name == "finish_research":
                finish = True
                messages.append(
                    ChatMessage.tool_response(
                        "Завершение запрошено", tool_call_id=tc.id, name=tc.name
                    )
                )
                continue
            started = time.monotonic()
            if tc.name == BATCH:
                result = self.provider.load_batch(
                    args, collected, res.objects_loaded, self.max_objects, self.max_context_chars
                )
                event["items"] = result.items
                failed |= not result.items or any(i.get("missing") for i in result.items)
                finish |= result.stop == "finish_research"
            else:
                previous = None
                query = args.get("query")
                if tc.name == "search_objects" and isinstance(query, str) and _normalize(query):
                    previous = next(
                        (
                            e
                            for e in res.trace[:-1]
                            if e.get("name") == tc.name
                            and isinstance(e["arguments"].get("query"), str)
                            and _normalize(e["arguments"]["query"]) == _normalize(query)
                        ),
                        None,
                    )
                if previous:
                    event["duplicate"] = True
                    event["repeat_of"] = previous["iteration"]
                    result = BatchResult(previous["result"])
                else:
                    result = BatchResult(self.provider.call(tc.name, args))
            elapsed = time.monotonic() - started
            event.update(result=result.text, elapsed_time=elapsed)
            self._emit(
                "tool_result",
                summary=f"{tc.name} · {len(result.text)} симв. · {elapsed * 1000:.2f} мс",
            )
            if result.stop in {"object_limit", "character_limit"}:
                return result.stop
            reply = result.text
            if event.get("duplicate"):
                short = f"Повтор, см. раунд {event['repeat_of']}."
                if len(short) < len(reply):
                    reply = short
                    event["reply"] = short
            messages.append(ChatMessage.tool_response(reply, tool_call_id=tc.id, name=tc.name))
        return "finish_research" if finish and not failed else ""
