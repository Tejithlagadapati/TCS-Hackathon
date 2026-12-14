"""Bounded Gemini ReAct agentic loop (MAX_AGENT_STEPS = 4) with grounding-repair retry."""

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
    part_id: str | None = None
    asset_id: int | None = None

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


def _build_gemini_success_response(
    answer_text: str,
    steps: int,
    query: str,
    part_id: str | None,
    asset_id: int | None,
    tools_called: list[str],
    collected_tool_results: dict[str, Any],
) -> AgentResponse:
    """Build a grounded Gemini AgentResponse enriched with deterministic actions, citations, and chart."""
    primary_tool = tools_called[0] if tools_called else select_offline_intent(query, part_id, asset_id)[0]
    _, actions, mini_chart = render_deterministic_answer(
        primary_tool,
        collected_tool_results,
        query=query,
    )
    resolved_part = part_id
    if not resolved_part:
        for key in ("get_part_details", "explain_recommendation"):
            if isinstance(collected_tool_results.get(key), dict) and collected_tool_results[key].get("part_id"):
                resolved_part = str(collected_tool_results[key]["part_id"])
                break
    resolved_asset = asset_id
    if resolved_asset is None:
        asset_res = collected_tool_results.get("get_asset_details")
        if isinstance(asset_res, dict) and asset_res.get("asset_id") is not None:
            resolved_asset = int(asset_res["asset_id"])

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
        part_id=resolved_part,
        asset_id=resolved_asset,
    )


def answer_query(
    query: str,
    state: dict[str, Any] | None = None,
    history: list[dict[str, Any]] | None = None,
    part_id: str | None = None,
    asset_id: int | None = None,
) -> AgentResponse:
    """Run bounded multi-step Gemini ReAct loop with grounding verification, one repair turn, and offline fallback."""
    if not is_in_domain_scope(query):
        return AgentResponse(
            answer=OFF_TOPIC_RESPONSE,
            grounded=True,
            mode="scope_guard",
            agent_steps=0,
            part_id=part_id,
            asset_id=asset_id,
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
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    candidate_models = [primary_model]
    for fallback_model in ("gemini-3-flash-preview", "gemini-3.6-flash"):
        if fallback_model not in candidate_models:
            candidate_models.append(fallback_model)
    as_of_date = str(resolved_state.get("as_of_date", config.AS_OF_DATE))

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        toolkit = PlannerToolkit(state=resolved_state)
        gen_config = types.GenerateContentConfig(
            system_instruction=build_system_prompt(as_of_date),
            tools=toolkit.as_callables(),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.1,
        )

        for model_name in candidate_models:
            contents = _build_gemini_contents(query, history, part_id, asset_id)
            collected_tool_results: dict[str, Any] = {}
            tools_called: list[str] = []
            steps = 0
            model_unavailable = False

            for step_idx in range(max_steps):
                steps = step_idx + 1
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=gen_config,
                    )
                except Exception as exc:
                    # Try next Gemini model on transient 429/503/404 availability errors before falling back offline
                    err_text = str(exc)
                    if any(code in err_text for code in ("429", "503", "500", "404", "UNAVAILABLE", "RESOURCE_EXHAUSTED")):
                        model_unavailable = True
                        break
                    raise

                fn_calls = getattr(response, "function_calls", None) or []
                if fn_calls:
                    if getattr(response, "candidates", None) and response.candidates[0].content:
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
                    ok, ungrounded = verify_grounding(answer_text, collected_tool_results)
                    if ok:
                        return _build_gemini_success_response(
                            answer_text=answer_text,
                            steps=steps,
                            query=query,
                            part_id=part_id,
                            asset_id=asset_id,
                            tools_called=tools_called,
                            collected_tool_results=collected_tool_results,
                        )

                    # Grounding rejected ungrounded numbers -> give Gemini ONE concise repair turn
                    if getattr(response, "candidates", None) and response.candidates[0].content:
                        contents.append(response.candidates[0].content)
                    else:
                        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=answer_text)]))

                    if collected_tool_results:
                        repair_prompt = (
                            f"Grounding check failed. These numeric tokens did NOT appear in the tool outputs: {ungrounded}. "
                            "Rewrite your answer using ONLY numbers that appear verbatim in the tool JSON outputs above. "
                            "Use dash bullet points (-) only; never use numbered lists or mention unreturned thresholds, "
                            "seeds, sample counts, or scale bounds."
                        )
                    else:
                        repair_prompt = (
                            f"Grounding check failed because no tool was called and numeric tokens {ungrounded} are unverified. "
                            "First call the relevant planner tool, then rewrite using ONLY numbers returned by that tool, "
                            "using dash bullet points (-) only."
                        )

                    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=repair_prompt)]))
                    steps += 1
                    try:
                        repair_resp = client.models.generate_content(
                            model=model_name,
                            contents=contents,
                            config=gen_config,
                        )
                    except Exception:
                        break
                    repair_text = (getattr(repair_resp, "text", None) or "").strip()
                    if repair_text:
                        ok_repair, _ = verify_grounding(repair_text, collected_tool_results)
                        if ok_repair:
                            return _build_gemini_success_response(
                                answer_text=repair_text,
                                steps=steps,
                                query=query,
                                part_id=part_id,
                                asset_id=asset_id,
                                tools_called=tools_called,
                                collected_tool_results=collected_tool_results,
                            )
                    # Repair still failed grounding or produced empty text -> deterministic offline fallback
                    break
                break

            if not model_unavailable:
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
