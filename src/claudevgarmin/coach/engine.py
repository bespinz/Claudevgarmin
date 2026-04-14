"""The coach engine — orchestrates Claude's tool-use loop."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import anthropic

from claudevgarmin.coach.prompts import (
    CHAT_OUTPUT_INSTRUCTIONS,
    COACH_SYSTEM_PREAMBLE,
    PLAN_OUTPUT_INSTRUCTIONS,
)
from claudevgarmin.coach.tools import TOOL_SCHEMAS, AthleteDataTools
from claudevgarmin.goals.registry import build_handler
from claudevgarmin.models.athlete import Athlete
from claudevgarmin.models.goal import Goal

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 8


@dataclass
class CoachReply:
    text: str
    tool_calls: list[dict[str, Any]]
    stop_reason: str
    usage: dict[str, Any]
    model: str


class CoachEngine:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        storage,
        athlete: Athlete,
        goal: Goal,
    ):
        if not api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY missing — set it in your .env or environment."
            )
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.storage = storage
        self.athlete = athlete
        self.goal = goal
        self.goal_briefing = build_handler(goal, athlete).briefing()
        self.tools = AthleteDataTools(
            storage=storage,
            athlete=athlete,
            goal_briefing_text=self.goal_briefing.to_prompt_block(),
        )

    # ---------- system prompt ----------

    def _system_blocks(self) -> list[dict[str, Any]]:
        """Split into a cacheable static preamble + a per-call dynamic block."""
        dynamic = self._build_dynamic_context()
        return [
            {
                "type": "text",
                "text": COACH_SYSTEM_PREAMBLE,
                # Mark the static preamble for caching. Anthropic charges
                # significantly less on cache hits — planning sessions
                # with big horizons especially benefit.
                "cache_control": {"type": "ephemeral"},
            },
            {
                "type": "text",
                "text": dynamic,
            },
        ]

    def _build_dynamic_context(self) -> str:
        a = self.athlete
        parts = [
            "## ATHLETE PROFILE",
            f"- Name: {a.name}",
            f"- Sex: {a.sex}",
            f"- Age: {a.age or 'unknown'}",
            f"- Height: {a.height_cm or 'unknown'} cm",
            f"- Weekly mileage (recent): {a.weekly_mileage_km or 'unknown'} km",
            f"- Years training: {a.years_training or 'unknown'}",
        ]
        if a.latest_snapshot:
            s = a.latest_snapshot
            parts += [
                "",
                "### Latest physiology",
                f"- Resting HR: {s.resting_hr}",
                f"- Max HR: {s.max_hr}",
                f"- LTHR: {s.lactate_threshold_hr}",
                f"- VO2max (self-reported / Garmin): {s.vo2max}",
                f"- FTP: {s.ftp_watts}",
                f"- Weight: {s.weight_kg} kg",
            ]
        if a.injury_history:
            parts += ["", "### Injury history", *[f"- {x}" for x in a.injury_history]]
        if a.constraints:
            parts += ["", "### Life constraints", *[f"- {x}" for x in a.constraints]]

        parts += ["", self.goal_briefing.to_prompt_block()]
        return "\n".join(parts)

    # ---------- the tool-use loop ----------

    def _call_once(self, messages: list[dict[str, Any]]) -> Any:
        return self.client.messages.create(
            model=self.model,
            max_tokens=8_000,
            system=self._system_blocks(),
            tools=TOOL_SCHEMAS,  # type: ignore[arg-type]
            messages=messages,
        )

    def run(self, user_text: str, *, is_planning: bool = False) -> CoachReply:
        """Run a full tool-use loop and return the final assistant text.

        Claude is allowed up to ``MAX_TOOL_ROUNDS`` rounds of tool calls
        before we force it to produce a final answer.
        """
        instruction_suffix = (
            PLAN_OUTPUT_INSTRUCTIONS if is_planning else CHAT_OUTPUT_INSTRUCTIONS
        )
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": f"{user_text}\n\n---\n{instruction_suffix}",
            }
        ]

        tool_calls: list[dict[str, Any]] = []
        last_usage: dict[str, Any] = {}
        final_text = ""

        for _ in range(MAX_TOOL_ROUNDS + 1):
            resp = self._call_once(messages)
            last_usage = {
                "input_tokens": resp.usage.input_tokens,
                "output_tokens": resp.usage.output_tokens,
                "cache_creation_input_tokens": getattr(
                    resp.usage, "cache_creation_input_tokens", 0
                ),
                "cache_read_input_tokens": getattr(
                    resp.usage, "cache_read_input_tokens", 0
                ),
            }

            if resp.stop_reason != "tool_use":
                # Final answer — collect all text blocks.
                final_text = "".join(
                    block.text for block in resp.content if block.type == "text"
                )
                return CoachReply(
                    text=final_text,
                    tool_calls=tool_calls,
                    stop_reason=resp.stop_reason,
                    usage=last_usage,
                    model=self.model,
                )

            # Otherwise we have tool_use blocks: run them, append results, loop.
            messages.append({"role": "assistant", "content": resp.content})

            tool_results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                log.info("Coach tool call: %s(%s)", block.name, block.input)
                result = self.tools.dispatch(block.name, block.input or {})
                tool_calls.append(
                    {"name": block.name, "input": block.input, "output": result}
                )
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    }
                )
            messages.append({"role": "user", "content": tool_results})

        # Safety: if we hit the cap, force a final synthesis turn.
        messages.append(
            {
                "role": "user",
                "content": (
                    "You've hit the tool-call limit. Stop calling tools and "
                    "produce your final answer now."
                ),
            }
        )
        final_resp = self.client.messages.create(
            model=self.model,
            max_tokens=8_000,
            system=self._system_blocks(),
            messages=messages,
        )
        final_text = "".join(
            block.text for block in final_resp.content if block.type == "text"
        )
        return CoachReply(
            text=final_text,
            tool_calls=tool_calls,
            stop_reason=final_resp.stop_reason,
            usage=last_usage,
            model=self.model,
        )
