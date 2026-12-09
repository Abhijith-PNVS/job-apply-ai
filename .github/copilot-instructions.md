# Agent development instructions

This project was built with the microsoft-foundry skill. Before working on or
answering questions about Foundry agents, read the microsoft-foundry skill first.
If you are in VS Code, read the vscode-microsoft-foundry skill first.

- Preserve the local LangGraph workflow and its human approval boundaries.
- Foundry-hosted reasoning must remain side-effect free.
- Resume export, browser fill, and application submission remain local actions.
- Never expose `.env`, `.azure/`, candidate data, resumes, or approval secrets.
