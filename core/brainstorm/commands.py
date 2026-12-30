from __future__ import annotations

from typing import Any

HELP_TEXT = """Available commands:

Discuss and gather evidence
  continue or Enter    Run another round of discussion with a fresh turn budget.
  summary              Show the latest checkpoint.
  feedback <text>      Add a constraint or comment, then continue the discussion.
                       Plain text also counts as feedback. The goal, evidence,
                       and draft are kept. Feedback clears approval.
  research [question]  Gather evidence on the question or current direction.
                       The default researcher searches Researcher memory.
  redirect <goal>      Start over with a new goal. Clears the working discussion
                       and draft and keeps evidence imported with the seed.

Choose and run experiments
  plan                 Draft or refresh the plan and display proposal names.
  edit_plan            Edit the draft as JSON in your text editor.
  dismiss <name>       Remove a proposal and its implementation plans.
  approve_plan A,C     Approve those exact proposal names, separated by commas.
                       With one proposal, approve_plan alone selects it.
                       Drafting, editing, or dismissing requires fresh approval.
  execute              Run each approved revision and print its status and run ID.
                       Retrying the same revision reuses its launch.

Session controls
  help                 Show this guide.
  exit                 Save and leave the session.
  Ctrl+C during a round pauses discussion at a checkpoint.

Start or resume from your shell
  python brainstorm.py --profile example --direction "Compare baselines"
  python brainstorm.py --profile example --resume-brainstorm SESSION_ID

  --list-profiles                 List available profile names.
  --brainstorm-config PATH        Choose a roles and tools YAML file (alias --config).
  --source-experiment ID          Import a previous result as starting evidence.
  --handoff ID | --proposal-seed ID | --next-step ID
                                  Import one saved handoff, proposal, or next step.
  python brainstorm.py --help           Show all launcher options.
"""


def parse_brainstorm_command(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {"type": "continue"}
    head, _, tail = raw.partition(" ")
    command = head.strip().lower()
    rest = tail.strip()

    if command == "help":
        return {"type": "help"}
    if command == "continue":
        return {"type": "continue"}
    if command == "summary":
        return {"type": "summary"}
    if command == "research":
        return {"type": "request_research", "query": rest}
    if command == "plan":
        return {"type": "draft_plan"}
    if command == "edit_plan":
        return {"type": "edit_plan"}
    if command == "approve_plan":
        return {"type": "approve_plan", "names": [name.strip() for name in rest.split(",") if name.strip()]}
    if command == "execute":
        return {"type": "start_execution"}
    if command == "exit":
        return {"type": "exit"}
    if command == "dismiss" and rest:
        return {"type": "dismiss", "name": rest}
    if command == "redirect" and rest:
        return {"type": "redirect", "text": rest}
    if command == "feedback":
        return {"type": "feedback", "text": rest}
    return {"type": "feedback", "text": raw}
