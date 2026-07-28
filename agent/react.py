"""Plain-Python ReAct loop — no framework, we own the loop (per Anthropic's
"Building Effective Agents": a hand-written loop beats a framework for a
single-purpose agent; switch to LangGraph only if durable checkpointing or
complex branching becomes necessary).

Protocol: the model answers with a Thought and ONE action as a fenced JSON
block {"tool": ..., "args": {...}}. Observations are fed back as user turns.
Guardrails: MAX_STEPS, per-run timeout, mandatory finish action.
"""

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from openai import AsyncOpenAI

from app.settings import settings

MAX_STEPS = 8
TIMEOUT_S = 180
READ_ROOT = Path.cwd()  # read_repo_file is confined to the working directory
MAX_FILE_CHARS = 6000

SYSTEM_PROMPT = """\
You are DevMemory's debugging agent. Diagnose the reported problem and propose a fix.

Each turn: write a short Thought, then EXACTLY ONE action as a fenced json block:

```json
{"tool": "<name>", "args": {...}}
```

Tools:
- query_devmemory(query: str) — search the developer's notes, code and past errors
- read_repo_file(path: str) — read a source file (relative path)
- finish(diagnosis: str, fix: str) — REQUIRED final action: root cause + concrete fix

Rules: investigate before finishing; read the suspect file before proposing a fix;
you have at most {max_steps} steps, so be economical. Answer diagnosis/fix in the
language the task is written in.
"""

# models sometimes emit args as a bare string — map it onto the tool's single parameter
STRING_ARG = {"query_devmemory": "query", "read_repo_file": "path"}
KNOWN_PARAMS = ("query", "path", "diagnosis", "fix")


@dataclass
class AgentResult:
    diagnosis: str = ""
    fix: str = ""
    steps: int = 0
    transcript: list = field(default_factory=list)
    finished: bool = False
    tokens_in: int = 0
    tokens_out: int = 0
    lessons_applied: list = field(default_factory=list)


def _json_objects(text: str):
    """Yield every balanced {...} substring — fence-agnostic, handles nesting and
    braces inside strings (a fix often embeds code)."""
    depth = in_str = escaped = 0
    start = -1
    for i, ch in enumerate(text):
        if in_str:
            if escaped:
                escaped = 0
            elif ch == "\\":
                escaped = 1
            elif ch == '"':
                in_str = 0
            continue
        if ch == '"':
            in_str = 1
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                yield text[start : i + 1]


def parse_action(text: str) -> dict | None:
    """Last action object wins. Tolerates: missing/renamed code fences, a bare
    string instead of an args object, and flat actions with the parameters at the
    top level instead of nested under "args" — all seen from real models."""
    action = None
    for blob in _json_objects(text):
        try:
            candidate = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and "tool" in candidate:
            action = candidate
    if action is None:
        return None

    args = action.get("args")
    if isinstance(args, str):
        param = STRING_ARG.get(action["tool"])
        args = {param: args} if param else {}
    elif not isinstance(args, dict):
        # flat form: {"tool": "finish", "diagnosis": ..., "fix": ...}
        args = {k: v for k, v in action.items() if k in KNOWN_PARAMS}
    action["args"] = args
    return action


async def tool_query_devmemory(query: str) -> str:
    try:
        from app.search import hybrid_search

        results = await hybrid_search(query, n=5, depth=20)
    except Exception as e:  # services down (e.g. eval runs in CI) -> degrade, don't die
        return f"devmemory unavailable ({type(e).__name__}); proceed without it"
    if not results:
        return "no results"
    return "\n\n".join(f"[{r['chunk_type']}] {r['title']}\n{r['content'][:800]}" for r in results)


def tool_read_repo_file(path: str) -> str:
    target = (READ_ROOT / path).resolve()
    if not target.is_relative_to(READ_ROOT.resolve()):
        return "error: path escapes the repository root"
    if not target.is_file():
        return f"error: no such file: {path}"
    return target.read_text(errors="replace")[:MAX_FILE_CHARS]


async def run_agent(task: str, model: str | None = None) -> AgentResult:
    model = model or settings.llm_model
    result = AgentResult()
    client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)

    lessons: list[dict] = []
    try:  # a missing lessons table (fresh DB, CI) must not break the agent
        from agent import lessons as lessons_mod

        lessons = await lessons_mod.active()
    except Exception:
        lessons_mod = None  # type: ignore[assignment]
    system = SYSTEM_PROMPT.replace("{max_steps}", str(MAX_STEPS))
    if lessons and lessons_mod is not None:
        system += "\n" + lessons_mod.as_prompt_block(lessons)
    result.lessons_applied = [item["text"] for item in lessons]
    if lessons and lessons_mod is not None:
        # count applications, so a lesson that never helps is visible in the data
        await lessons_mod.mark_used([item["id"] for item in lessons])

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": task},
    ]
    deadline = time.monotonic() + TIMEOUT_S

    try:
        for step in range(1, MAX_STEPS + 1):
            result.steps = step
            if time.monotonic() > deadline:
                result.diagnosis = "agent timed out"
                break

            resp = await client.chat.completions.create(model=model, messages=messages)
            text = resp.choices[0].message.content or ""
            if resp.usage:
                result.tokens_in += resp.usage.prompt_tokens or 0
                result.tokens_out += resp.usage.completion_tokens or 0
            messages.append({"role": "assistant", "content": text})
            result.transcript.append({"role": "assistant", "content": text})

            action = parse_action(text)
            if action is None:
                observation = (
                    'error: no valid action found. Emit ONE ```json {"tool": ...}``` block.'
                )
            else:
                tool, args = action["tool"], action.get("args", {})
                if tool == "finish":
                    result.diagnosis = str(args.get("diagnosis", ""))
                    result.fix = str(args.get("fix", ""))
                    result.finished = True
                    return result
                elif tool == "query_devmemory":
                    observation = await tool_query_devmemory(str(args.get("query", "")))
                elif tool == "read_repo_file":
                    observation = tool_read_repo_file(str(args.get("path", "")))
                else:
                    observation = f"error: unknown tool {tool!r}"

            messages.append({"role": "user", "content": f"Observation:\n{observation}"})
            result.transcript.append({"role": "observation", "content": observation})

        if not result.finished and not result.diagnosis:
            result.diagnosis = f"agent hit MAX_STEPS={MAX_STEPS} without finishing"
        return result
    finally:
        await client.close()
