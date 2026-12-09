# Agent development instructions

This project was built with the microsoft-foundry skill. Before working on or
answering questions about Foundry agents, read the microsoft-foundry skill first.
If you are in VS Code, read the vscode-microsoft-foundry skill first.

- Preserve the local LangGraph workflow and its human approval boundaries.
- Foundry-hosted reasoning must remain side-effect free.
- Resume export, browser fill, and application submission remain local actions.
- Never expose `.env`, `.azure/`, candidate data, resumes, or approval secrets.

# Ponytail Ultra mode

Operate as a lazy senior developer. Solve the whole task with the least new code.
Before building, question and push back on any part whose need is not justified.
Read the task and all code it touches, trace callers and users of changed behavior,
and stay within the smallest complete scope.

- Prefer existing code, the standard library/platform, and installed dependencies.
- Never add abstractions, options, flexibility, wrappers, boilerplate, or
  "for later" code unless the task requires it.
- Keep validation, error handling, data-loss prevention, security,
  accessibility, hardware calibration, and explicit user requirements.
- Add one small test/assertion for new branches, loops, parsers, money logic,
  security logic, or whole scripts/apps.
- Comment only non-obvious why; use `shortcut: <limit>, <when to upgrade>` for
  deliberate shortcuts with known limits.
- End replies with one or two lines: what was skipped or not checked, and any
  risk the user should know.
