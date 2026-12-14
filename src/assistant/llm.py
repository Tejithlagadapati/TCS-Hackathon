"""Bounded Gemini ReAct agentic loop (MAX_AGENT_STEPS = 4) with strict grounding gate."""

from __future__ import annotations

import os
from typing import Any

from pydantic import BaseModel, Field

import config
from src.assistant.fallback import (
    _extract_citations_from_results,
    answer_query_offline,
    render_deterministic_answer,
    select_offline_intent,
)
from src.assistant.grounding import verify_grounding
from src.assistant.prompts import OFF_TOPIC_RESPONSE, build_system_prompt, is_in_domain_scope
from src.assistant.tools import PlannerToolkit, _resolve_state


class AgentResponse(BaseModel):
    """Structured response returned by the Maintenance & Stores Planning Copilot."""

    answer: str
    grounded: bool = True
    mode: str = "offline"
    agent_steps: int = 0
    citations: list[dict[str, Any]] = Field(default_factory=list)
    structured_actions: list[dict[str, Any]] = Field(default_factory=list)
    mini_chart: dict[str, Any] | None = None
    tool_results: dict[str, Any] = Field(default_factory=dict)
    tools_called: list[str] = Field(default_factory=list)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __contains__(self, key: str) -> bool:
        return key in self.model_fields

    def keys(self) -> Any:
        return self.model_fields.keys()

    def items(self) -> Any:
        return self.model_dump().items()

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


def _build_gemini_contents(
    query: str,
    history: list[dict[str, Any]] | None,
    part_id: str | None,
    asset_id: int | None,
) -> list[Any]:
    """Build conversation contents list for google-genai generate_content."""
    from google.genai import types

    contents: list[Any] = []
    for msg in (history or [])[-6:]:
        role = "model" if msg.get("role") == "assistant" else "user"
        text = str(msg.get("content", "")).strip()
        if text:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))

    context_prefix = ""
    if part_id:
        context_prefix += f"[UI Context: selected part_id={part_id}] "
    if asset_id is not None:
        context_prefix += f"[UI Context: selected asset_id={asset_id}] "
    user_text = f"{context_prefix}{query}".strip()
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_text)]))
    return contents


def answer_query(
    query: str,
    state: dict[str, Any] | None = None,
    history: list[dict[str, Any]] | None = None,
    part_id: str | None = None,
    asset_id: int | None = None,
) -> AgentResponse:
    """Run bounded multi-step Gemini ReAct loop with automatic grounding verification and offline fallback."""
    if not is_in_domain_scope(query):
        return AgentResponse(
            answer=OFF_TOPIC_RESPONSE,
            grounded=True,
            mode="scope_guard",
            agent_steps=0,
        )

    resolved_state = _resolve_state(state)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        offline = answer_query_offline(
            query=query,
            state=resolved_state,
            history=history,
            part_id=part_id,
            asset_id=asset_id,
        )
        return AgentResponse(**offline)

    max_steps = int(getattr(config, "MAX_AGENT_STEPS", 4))
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    as_of_date = str(resolved_state.get("as_of_date", config.AS_OF_DATE))

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        toolkit = PlannerToolkit(state=resolved_state)
        contents = _build_gemini_contents(query, history, part_id, asset_id)
        gen_config = types.GenerateContentConfig(
            system_instruction=build_system_prompt(as_of_date),
            tools=toolkit.as_callables(),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.1,
        )

        collected_tool_results: dict[str, Any] = {}
        tools_called: list[str] = []
        steps = 0

        for step_idx in range(max_steps):
            steps = step_idx + 1
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=gen_config,
            )

            fn_calls = getattr(response, "function_calls", None) or []
            if fn_calls:
                if response.candidates and response.candidates[0].content:
                    contents.append(response.candidates[0].content)

                response_parts: list[Any] = []
                for fc in fn_calls:
                    name = str(fc.name)
                    args = dict(fc.args or {})
                    result = toolkit.dispatch(name, args)
                    key = name if name not in collected_tool_results else f"{name}_{len(tools_called)}"
                    collected_tool_results[key] = result
                    tools_called.append(name)
                    response_parts.append(
                        types.Part.from_function_response(name=name, response={"result": result})
                    )
                contents.append(types.Content(role="user", parts=response_parts))
                continue

            answer_text = (getattr(response, "text", None) or "").strip()
            if answer_text:
                ok, _ = verify_grounding(answer_text, collected_tool_results)
                if ok:
                    primary_tool = tools_called[0] if tools_called else select_offline_intent(query, part_id, asset_id)[0]
                    _, actions, mini_chart = render_deterministic_answer(
                        primary_tool,
                        {primary_tool: collected_tool_results.get(primary_tool, {})},
                    )
                    return AgentResponse(
                        answer=answer_text,
                        grounded=True,
                        mode="gemini",
                        agent_steps=steps,
                        citations=_extract_citations_from_results(collected_tool_results),
                        structured_actions=actions,
                        mini_chart=mini_chart,
                        tool_results=collected_tool_results,
                        tools_called=tools_called,
                    )
                # Grounding rejected ungrounded numbers -> fall back deterministically
                break
            break
    except Exception:
        pass

    offline = answer_query_offline(
        query=query,
        state=resolved_state,
        history=history,
        part_id=part_id,
        asset_id=asset_id,
    )
    return AgentResponse(**offline)
