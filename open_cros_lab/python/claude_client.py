"""Asks Claude for programs through the Claude Code command line, for OpenEvolve.

OpenEvolve's own `claude_code` provider starts the command with its file tools on, in the
current folder, and does not report what a call cost. This one lets the model search and
read the web, but gives it no settings, an empty folder and nothing that reads files or runs
code here, so that it can't find the answers (SPEC §10.3). It writes every call to
`calls.jsonl` and stops at the budget.
"""

import asyncio
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from openevolve.llm.base import LLMInterface

RUN_VARIABLE = "CROS_EVOLVE_RUN"
BUDGET_VARIABLE = "CROS_EVOLVE_BUDGET_USD"


# Only what works on the web. Read, Bash and the like would reach the clean stems.
TOOLS = "WebSearch,WebFetch"


class Stopped(RuntimeError):
    """No more calls in this run."""


def spent(calls):
    """Dollars at list prices. A subscription is not billed this way."""
    if not calls.exists():
        return 0.0
    return sum(json.loads(line)["cost_usd"] for line in calls.open())


def command(model, effort, system, budget_usd):
    return [
        "claude",
        "--print",
        *["--model", model],
        *["--effort", effort],
        *["--output-format", "json"],
        *["--system-prompt", system],
        *["--max-budget-usd", str(budget_usd)],
        "--no-session-persistence",
        # Without the second flag the tools would ask for permission and be refused.
        *["--tools", TOOLS],
        *["--allowedTools", TOOLS],
        # No servers, settings, project instructions or commands.
        "--strict-mcp-config",
        *["--setting-sources", ""],
        "--disable-slash-commands",
    ]


def environment():
    """Without what an enclosing Claude Code session sets for its own children."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}


class ClaudeClient(LLMInterface):
    def __init__(self, config):
        self.model = config.name
        self.effort = config.reasoning_effort or "medium"
        self.timeout = config.timeout
        self.call_budget = config.max_budget_usd
        self.retries = config.retries
        self.last_usage = None

    async def generate(self, prompt, **kwargs):
        system = kwargs.pop("system_message", "")
        messages = [{"role": "user", "content": prompt}]
        return await self.generate_with_context(system, messages, **kwargs)

    async def generate_with_context(self, system_message, messages, **kwargs):
        prompt = "\n\n".join(message["content"] for message in messages)
        for attempt in range(self.retries + 1):
            try:
                return await asyncio.to_thread(self.ask, system_message, prompt)
            except Stopped:
                raise
            except (RuntimeError, ValueError, subprocess.TimeoutExpired):
                if attempt == self.retries:
                    raise
                await asyncio.sleep(10)

    def ask(self, system, prompt):
        run = Path(os.environ[RUN_VARIABLE])
        budget = float(os.environ[BUDGET_VARIABLE])
        calls = run / "calls.jsonl"
        if (run / "stop").exists():
            raise Stopped((run / "stop").read_text())
        # Counts this call at its most, so that the total can't pass the budget.
        if spent(calls) + self.call_budget > budget:
            raise Stopped(f"${spent(calls):.2f} of ${budget:.2f} is spent")

        start = time.monotonic()
        # Stands if the call never answers, because it may still have cost this much.
        record = {"model": self.model, "cost_usd": self.call_budget, "ok": False}
        try:
            with tempfile.TemporaryDirectory() as empty:
                done = subprocess.run(
                    command(self.model, self.effort, system, self.call_budget),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    cwd=empty,
                    env=environment(),
                    check=False,
                )
            answer = json.loads(done.stdout)
            usage = answer["usage"]
            read = usage["cache_read_input_tokens"]
            written = usage["cache_creation_input_tokens"]
            tokens_in = usage["input_tokens"] + read + written
            record |= {
                "cost_usd": answer["total_cost_usd"],
                "prompt_tokens": tokens_in,
                "completion_tokens": usage["output_tokens"],
                "total_tokens": tokens_in + usage["output_tokens"],
                "turns": answer["num_turns"],
                "ok": not answer["is_error"],
            }
            if answer["is_error"] or not answer.get("result"):
                raise RuntimeError(f"no answer: {answer.get('subtype')}")
            self.last_usage = {k: v for k, v in record.items() if "tokens" in k}
            return answer["result"]
        finally:
            record["seconds"] = round(time.monotonic() - start, 1)
            with calls.open("a") as log:
                log.write(json.dumps(record) + "\n")
