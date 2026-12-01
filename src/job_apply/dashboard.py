"""Minimal localhost dashboard and JSON API."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from job_apply.candidate import CandidateProfileRepository
from job_apply.documents import (
    SUPPORTED_INPUTS,
    export_markdown_docx,
    export_markdown_pdf,
    read_resume,
)
from job_apply.foundry_model import build_foundry_chat_model
from job_apply.foundry_workflow import HostedResult
from job_apply.jd_resume import JDResumeResult, build_jd_resume_graph
from job_apply.storage import ApplicationStatus, SQLiteApplicationStore


_MAX_INPUT_BYTES = 5_000_000
_MAX_TEXT_CHARACTERS = 100_000


class ResumeGenerator(Protocol):
    async def generate(self, resume_text: str, job_text: str) -> HostedResult | JDResumeResult: ...


class FoundryResumeGenerator:
    def __init__(self) -> None:
        self._graph = None

    async def generate(self, resume_text: str, job_text: str, *, diagnostics: bool = False) -> JDResumeResult:
        if self._graph is None:
            self._graph = build_jd_resume_graph(build_foundry_chat_model())
        state = await self._graph.ainvoke(
            {"messages": [{"role": "user", "content": f"RESUME:\n{resume_text}\n\nJOB DESCRIPTION:\n{job_text}"}],
             "diagnostics_enabled": diagnostics}
        )
        return JDResumeResult.model_validate_json(state["messages"][-1].content)


class GenerationResponse(BaseModel):
    result: HostedResult | JDResumeResult
    source: str


class OdtDownloadRequest(BaseModel):
    markdown: str


def _dashboard_html() -> str:
    return r"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>Job Apply AI · Mission Control</title>
  <style>
    :root {
      --ink: #f5f7ee;
      --muted: #a6ad9d;
      --dim: #70786d;
      --panel: rgba(20, 24, 21, .86);
      --panel-strong: #191e1a;
      --line: rgba(218, 229, 204, .13);
      --lime: #c7f36a;
      --mint: #7fe0b6;
      --amber: #f2bd68;
      --rose: #f08184;
      --blue: #8fb9ff;
      --shadow: 0 28px 70px rgba(0, 0, 0, .34);
    }
    * { box-sizing: border-box; }
    html { background: #0b0e0c; }
    body {
      min-height: 100vh;
      margin: 0;
      color: var(--ink);
      background:
        radial-gradient(circle at 13% -4%, rgba(199, 243, 106, .14), transparent 31rem),
        radial-gradient(circle at 91% 12%, rgba(127, 224, 182, .10), transparent 27rem),
        #0b0e0c;
      font: 15px/1.55 Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    body::before {
      content: "";
      position: fixed;
      inset: 0;
      pointer-events: none;
      opacity: .24;
      background-image: linear-gradient(rgba(255,255,255,.025) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.025) 1px, transparent 1px);
      background-size: 36px 36px;
      mask-image: linear-gradient(to bottom, black, transparent 72%);
    }
    button, input, select { font: inherit; }
    button, a { -webkit-tap-highlight-color: transparent; }
    .shell { width: min(1460px, calc(100% - 40px)); margin: 0 auto; padding: 24px 0 48px; }
    .topbar { display: flex; align-items: center; justify-content: space-between; gap: 24px; margin-bottom: 58px; }
    .brand { display: flex; align-items: center; gap: 12px; font-weight: 760; letter-spacing: -.02em; }
    .brand-mark { display: grid; place-items: center; width: 35px; height: 35px; border: 1px solid rgba(199,243,106,.34); border-radius: 10px; background: rgba(199,243,106,.10); color: var(--lime); box-shadow: inset 0 0 22px rgba(199,243,106,.08); }
    .brand-mark svg { width: 20px; }
    .nav-actions { display: flex; align-items: center; gap: 10px; }
    .health { display: flex; align-items: center; gap: 8px; padding: 9px 13px; border: 1px solid var(--line); border-radius: 999px; color: var(--muted); background: rgba(255,255,255,.025); font-size: 13px; }
    .health i { width: 7px; height: 7px; border-radius: 50%; background: var(--mint); box-shadow: 0 0 0 4px rgba(127,224,182,.10); }
    .button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 40px; padding: 0 15px; border: 1px solid var(--line); border-radius: 10px; background: rgba(255,255,255,.035); color: var(--ink); text-decoration: none; cursor: pointer; transition: .2s ease; }
    .button:hover { transform: translateY(-1px); border-color: rgba(199,243,106,.34); background: rgba(199,243,106,.07); }
    .button.primary { border-color: transparent; background: var(--lime); color: #18200d; font-weight: 760; }
    .button svg { width: 16px; height: 16px; }
    .hero { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 36px; margin-bottom: 30px; }
    .eyebrow { margin: 0 0 10px; color: var(--lime); font: 700 12px/1.2 ui-monospace, SFMono-Regular, Consolas, monospace; letter-spacing: .13em; text-transform: uppercase; }
    h1 { max-width: 790px; margin: 0; font-size: clamp(38px, 5vw, 68px); line-height: .98; letter-spacing: -.055em; font-weight: 650; }
    .hero-copy { max-width: 670px; margin: 20px 0 0; color: var(--muted); font-size: 17px; }
    .hero-note { width: 280px; padding: 18px 19px; border-left: 2px solid var(--lime); background: linear-gradient(90deg, rgba(199,243,106,.07), transparent); color: var(--muted); }
    .hero-note strong { display: block; margin-bottom: 5px; color: var(--ink); font-size: 13px; text-transform: uppercase; letter-spacing: .08em; }
    .metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
    .metric, .panel { border: 1px solid var(--line); background: var(--panel); box-shadow: var(--shadow); backdrop-filter: blur(16px); }
    .metric { position: relative; min-height: 147px; padding: 20px; border-radius: 16px; overflow: hidden; }
    .metric::after { content: ""; position: absolute; right: -24px; bottom: -48px; width: 120px; height: 120px; border: 1px solid rgba(199,243,106,.10); border-radius: 50%; }
    .metric-label { color: var(--muted); font-size: 13px; }
    .metric-value { display: block; margin-top: 12px; font: 600 42px/1 ui-monospace, SFMono-Regular, Consolas, monospace; letter-spacing: -.06em; }
    .metric-foot { display: flex; align-items: center; gap: 7px; margin-top: 14px; color: var(--dim); font-size: 12px; }
    .metric-foot i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
    .layout { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(310px, .75fr); gap: 12px; }
    .panel { border-radius: 16px; overflow: hidden; }
    .panel-head { display: flex; align-items: center; justify-content: space-between; gap: 18px; padding: 18px 20px; border-bottom: 1px solid var(--line); }
    .panel-title { margin: 0; font-size: 15px; font-weight: 700; }
    .panel-subtitle { margin: 3px 0 0; color: var(--dim); font-size: 12px; }
    .toolbar { display: flex; align-items: center; gap: 8px; }
    .search { width: min(260px, 34vw); height: 36px; padding: 0 12px; color: var(--ink); border: 1px solid var(--line); border-radius: 9px; outline: 0; background: rgba(255,255,255,.025); }
    .search:focus { border-color: rgba(199,243,106,.42); box-shadow: 0 0 0 3px rgba(199,243,106,.07); }
    .pipeline { display: grid; grid-template-columns: repeat(6, 1fr); gap: 1px; padding: 1px; background: var(--line); }
    .stage { min-height: 74px; padding: 13px 12px; background: var(--panel-strong); }
    .stage-label { display: block; color: var(--dim); font-size: 10px; text-transform: uppercase; letter-spacing: .1em; }
    .stage strong { display: block; margin-top: 7px; font: 600 19px/1 ui-monospace, SFMono-Regular, Consolas, monospace; }
    .table-wrap { min-height: 376px; overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; }
    th { padding: 12px 20px; color: var(--dim); border-bottom: 1px solid var(--line); text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: .11em; font-weight: 700; }
    td { padding: 17px 20px; border-bottom: 1px solid rgba(218,229,204,.075); vertical-align: middle; }
    tbody tr { transition: background .16s ease; }
    tbody tr:hover { background: rgba(199,243,106,.035); }
    .job-name { font-weight: 700; letter-spacing: -.015em; }
    .job-meta { display: block; max-width: 340px; margin-top: 3px; overflow: hidden; color: var(--dim); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
    .status { display: inline-flex; align-items: center; gap: 7px; padding: 5px 9px; border: 1px solid currentColor; border-radius: 999px; font-size: 11px; text-transform: uppercase; letter-spacing: .06em; }
    .status::before { content: ""; width: 5px; height: 5px; border-radius: 50%; background: currentColor; }
    .status.prepared { color: var(--amber); }
    .status.submitted { color: var(--blue); }
    .status.interview { color: var(--mint); }
    .status.offer { color: var(--lime); }
    .status.rejected, .status.withdrawn { color: var(--rose); }
    .date { color: var(--muted); font: 12px/1.4 ui-monospace, SFMono-Regular, Consolas, monospace; }
    .empty { display: grid; min-height: 310px; place-items: center; padding: 30px; text-align: center; color: var(--muted); }
    .empty[hidden] { display: none; }
    .empty strong { display: block; margin-bottom: 6px; color: var(--ink); font-size: 17px; }
    .profile-card { padding: 22px; }
    .profile-top { display: flex; align-items: center; gap: 14px; }
    .avatar { display: grid; flex: 0 0 auto; place-items: center; width: 52px; height: 52px; border: 1px solid rgba(199,243,106,.25); border-radius: 14px; background: linear-gradient(135deg, rgba(199,243,106,.18), rgba(127,224,182,.06)); color: var(--lime); font-size: 18px; font-weight: 800; }
    .profile-name { margin: 0; font-size: 18px; letter-spacing: -.025em; }
    .profile-headline { margin: 3px 0 0; color: var(--muted); font-size: 12px; }
    .section-label { margin: 25px 0 10px; color: var(--dim); font-size: 10px; text-transform: uppercase; letter-spacing: .12em; font-weight: 800; }
    .chips { display: flex; flex-wrap: wrap; gap: 7px; }
    .chip { padding: 6px 9px; border: 1px solid var(--line); border-radius: 8px; background: rgba(255,255,255,.025); color: var(--muted); font-size: 11px; }
    .target { display: flex; align-items: center; gap: 9px; padding: 10px 0; border-bottom: 1px solid rgba(218,229,204,.07); color: var(--muted); font-size: 13px; }
    .target::before { content: "↗"; color: var(--lime); }
    .boundary { margin-top: 22px; padding: 14px; border: 1px solid rgba(199,243,106,.14); border-radius: 11px; background: rgba(199,243,106,.045); color: var(--muted); font-size: 12px; }
    .boundary strong { color: var(--lime); }
    .studio { margin-bottom: 12px; }
    .studio-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 1px; background: var(--line); }
    .input-pane { padding: 20px; background: var(--panel-strong); }
    .input-pane label { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 9px; color: var(--ink); font-size: 12px; font-weight: 700; }
    .input-pane label span { color: var(--dim); font-weight: 500; }
    .textarea { display: block; width: 100%; min-height: 230px; resize: vertical; padding: 14px; border: 1px solid var(--line); border-radius: 11px; outline: none; background: #101411; color: var(--ink); line-height: 1.55; }
    .textarea:focus { border-color: rgba(199,243,106,.42); box-shadow: 0 0 0 3px rgba(199,243,106,.07); }
    .upload { display: flex; align-items: center; gap: 10px; margin: 11px 0 0; color: var(--muted); font-size: 12px; }
    .upload input { max-width: 100%; color: var(--muted); }
    .studio-actions { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 20px; border-top: 1px solid var(--line); }
    .studio-status { color: var(--muted); font-size: 12px; }
    .studio-status.busy { color: var(--lime); }
    .result { display: none; margin-bottom: 12px; }
    .result.visible { display: block; }
    .result-grid { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(300px, .6fr); }
    .resume-output { min-height: 420px; padding: 24px; border-right: 1px solid var(--line); white-space: pre-wrap; overflow-wrap: anywhere; font: 13px/1.62 ui-monospace, SFMono-Regular, Consolas, monospace; background: #101411; }
    .review-output { padding: 22px; }
    .score { font: 600 46px/1 ui-monospace, SFMono-Regular, Consolas, monospace; color: var(--lime); letter-spacing: -.06em; }
    .review-list { margin: 14px 0 0; padding-left: 18px; color: var(--muted); }
    .review-list li { margin: 7px 0; }
    .analysis { display: none; margin-bottom: 12px; }
    .analysis.visible { display: block; }
    .analysis-grid { display: grid; grid-template-columns: minmax(260px, .55fr) minmax(0, 1.45fr); }
    .analysis-summary { padding: 22px; border-right: 1px solid var(--line); }
    .identity { margin: 4px 0 16px; font-size: 22px; letter-spacing: -.025em; }
    .identity-meta { color: var(--muted); text-transform: capitalize; }
    .coverage-row { display: grid; grid-template-columns: minmax(110px, 1fr) 2fr 42px; align-items: center; gap: 10px; margin: 10px 0; color: var(--muted); font-size: 12px; }
    .coverage-bar { height: 7px; border-radius: 99px; overflow: hidden; background: rgba(255,255,255,.06); }
    .coverage-bar i { display: block; height: 100%; background: linear-gradient(90deg, var(--mint), var(--lime)); }
    .routing-card { margin-top: 20px; padding: 14px; border: 1px solid var(--line); border-radius: 11px; background: rgba(255,255,255,.025); }
    .routing-card strong { display: block; margin-bottom: 5px; color: var(--lime); text-transform: capitalize; }
    .requirements { overflow-x: auto; }
    .requirements table { min-width: 820px; }
    .requirements td { vertical-align: top; font-size: 12px; }
    .requirement-text { min-width: 210px; color: var(--ink); font-weight: 650; }
    .evidence { max-width: 300px; color: var(--muted); }
    .evidence div + div { margin-top: 5px; }
    .state { display: inline-flex; padding: 3px 7px; border: 1px solid currentColor; border-radius: 999px; text-transform: capitalize; }
    .state.exact { color: var(--lime); }
    .state.transferable { color: var(--blue); }
    .state.unsupported, .state.contradictory { color: var(--rose); }
    .analysis-notes { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px; border-top: 1px solid var(--line); background: var(--line); }
    .analysis-note { min-height: 110px; padding: 18px 20px; background: var(--panel-strong); }
    .analysis-note ul { margin: 8px 0 0; padding-left: 18px; color: var(--muted); font-size: 12px; }
    .copy-button { margin-left: auto; }
    .skeleton { position: relative; overflow: hidden; color: transparent !important; background: rgba(255,255,255,.04); border-radius: 6px; }
    .skeleton::after { content: ""; position: absolute; inset: 0; transform: translateX(-100%); background: linear-gradient(90deg, transparent, rgba(255,255,255,.07), transparent); animation: shine 1.3s infinite; }
    .error-banner { display: none; margin-bottom: 12px; padding: 12px 16px; border: 1px solid rgba(240,129,132,.3); border-radius: 12px; color: #ffc0c2; background: rgba(240,129,132,.08); }
    .error-banner.visible { display: block; }
    @keyframes shine { to { transform: translateX(100%); } }
    @media (max-width: 980px) {
      .hero { grid-template-columns: 1fr; }
      .hero-note { width: auto; }
      .metrics { grid-template-columns: repeat(2, 1fr); }
      .layout, .studio-grid, .result-grid, .analysis-grid { grid-template-columns: 1fr; }
      .resume-output, .analysis-summary { border-right: 0; border-bottom: 1px solid var(--line); }
      .analysis-notes { grid-template-columns: 1fr; }
    }
    @media (max-width: 680px) {
      .shell { width: min(100% - 24px, 1460px); padding-top: 14px; }
      .topbar { margin-bottom: 38px; }
      .health { display: none; }
      .nav-actions .button span { display: none; }
      .hero { margin-bottom: 24px; }
      .hero-copy { font-size: 15px; }
      .metrics { grid-template-columns: 1fr 1fr; }
      .metric { min-height: 125px; padding: 16px; }
      .metric-value { font-size: 34px; }
      .panel-head { align-items: flex-start; flex-direction: column; }
      .toolbar, .search { width: 100%; }
      .pipeline { grid-template-columns: repeat(3, 1fr); }
      th:nth-child(3), td:nth-child(3) { display: none; }
      th, td { padding-left: 14px; padding-right: 14px; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M5 6.5h14M5 12h9M5 17.5h6" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="m16 14 3 3 3-5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
        <span>Job Apply AI</span>
      </div>
      <div class="nav-actions">
        <div class="health"><i></i><span>Local control plane</span></div>
        <a class="button" href="/api/applications" aria-label="Open applications JSON"><svg viewBox="0 0 24 24" fill="none"><path d="M8 9 4 12l4 3m8-6 4 3-4 3m-3-9-2 12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg><span>API</span></a>
        <button class="button primary" id="refresh" type="button"><svg viewBox="0 0 24 24" fill="none"><path d="M20 11a8 8 0 1 0-2.34 5.66M20 11V5m0 6h-6" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg><span>Refresh</span></button>
      </div>
    </header>

    <section class="hero">
      <div>
        <p class="eyebrow">Application intelligence / local first</p>
        <h1>Turn evidence into interviews.</h1>
        <p class="hero-copy">A focused command center for tailored applications, human approvals, and outcomes—without giving the cloud permission to act for you.</p>
      </div>
      <aside class="hero-note"><strong>Approval boundary</strong>Foundry reasons. Your machine exports and fills. You approve every external action.</aside>
    </section>

    <div id="error" class="error-banner" role="alert"></div>

    <section class="panel studio" aria-labelledby="studio-title">
      <div class="panel-head">
        <div><h2 class="panel-title" id="studio-title">Tailored resume studio</h2><p class="panel-subtitle">Add your source resume and the complete job description. The resume supplies identity, education and employment periods. The job description drives proposed role titles, skills and STAR bullets for your review.</p></div>
      </div>
      <form id="generate-form">
        <div class="studio-grid">
          <div class="input-pane">
            <label for="resume-text">Source resume <span>Paste or upload</span></label>
            <textarea class="textarea" id="resume-text" name="resume_text" placeholder="Paste your current resume text here…"></textarea>
            <div class="upload"><input id="resume-file" name="resume_file" type="file" accept=".txt,.md,.docx,.pdf"><span>TXT, MD, DOCX, PDF · 5 MB max</span></div>
          </div>
          <div class="input-pane">
            <label for="job-description">Job description <span>Required</span></label>
            <textarea class="textarea" id="job-description" name="job_description" placeholder="Paste the full role description, including required and preferred qualifications…" required></textarea>
          </div>
        </div>
        <div class="studio-actions">
          <span class="studio-status" id="generation-status">Nothing leaves this local UI except the text sent to your configured Foundry project.</span>
          <label><input type="checkbox" name="diagnostics" value="true"> Show run diagnostics (no resume text)</label>
          <button class="button primary" id="generate" type="submit"><span>Generate tailored resume</span></button>
        </div>
      </form>
    </section>

    <section class="panel result" id="result" aria-live="polite">
      <div class="panel-head">
        <div><h2 class="panel-title">Generated resume</h2><p class="panel-subtitle" id="result-status">Awaiting local review</p></div>
        <div class="nav-actions">
          <button class="button copy-button" id="copy-resume" type="button"><span>Copy Markdown</span></button>
          <button class="button download-resume" data-format="docx" type="button" disabled><span>Download DOCX</span></button>
          <button class="button download-resume" data-format="pdf" type="button" disabled><span>Download PDF</span></button>
        </div>
      </div>
      <div class="result-grid">
        <pre class="resume-output" id="resume-output"></pre>
        <aside class="review-output">
          <p class="profile-headline" id="target-role" hidden></p>
          <p class="section-label">Tech God · technical review (out of 100)</p>
          <ul class="review-list" id="core-stack-gaps" hidden></ul>
          <details id="diagnostics-panel" hidden><summary>Run diagnostics</summary><pre id="diagnostics-output"></pre></details>
          <div class="score" id="review-score">—</div>
          <p id="review-verdict" class="profile-headline"></p>
          <ul class="review-list" id="review-findings"></ul>
          <p class="section-label" id="jd-match-score"></p>
          <details><summary>Requirement checklist</summary><ul class="review-list" id="jd-requirements"></ul></details>
          <details id="preference-panel" hidden><summary>Compare the previous version</summary>
            <pre id="previous-version" style="white-space:pre-wrap"></pre>
            <p>Optional human feedback: download one private preference example containing the job description and both resumes. Nothing is uploaded or used for training automatically.</p>
            <button type="button" class="button" data-preference="final">Prefer final version</button>
            <button type="button" class="button" data-preference="previous">Prefer previous version</button>
          </details>
          <div class="boundary"><strong>Review required.</strong> Generation does not export, autofill, or submit an application.</div>
        </aside>
      </div>
    </section>

    <section class="panel analysis" id="match-analysis" aria-labelledby="match-analysis-title">
      <div class="panel-head"><div><h2 class="panel-title" id="match-analysis-title">Match analysis</h2><p class="panel-subtitle">Deterministic, evidence-linked requirement coverage</p></div></div>
      <div class="analysis-grid">
        <aside class="analysis-summary">
          <p class="section-label">Target role identity</p>
          <h3 class="identity" id="analysis-role">—</h3>
          <p class="identity-meta" id="analysis-identity"></p>
          <p class="section-label">Weighted coverage</p>
          <div id="coverage-summary"></div>
          <div class="routing-card"><strong id="routing-decision">—</strong><span id="routing-checks"></span></div>
        </aside>
        <div class="requirements">
          <table><thead><tr><th>Requirement</th><th>Priority / category</th><th>Evidence</th><th>Source evidence</th><th>Suggested placement</th></tr></thead><tbody id="requirement-rows"></tbody></table>
        </div>
      </div>
      <div class="analysis-notes">
        <div class="analysis-note"><strong>Exact-tool checklist</strong><ul id="exact-tools"></ul></div>
        <div class="analysis-note"><strong>Unsupported gaps</strong><ul id="unsupported-gaps"></ul></div>
        <div class="analysis-note"><strong>Verifier failures</strong><ul id="verifier-failures"></ul></div>
      </div>
    </section>

    <section class="metrics" aria-label="Pipeline metrics">
      <article class="metric"><span class="metric-label">Applications tracked</span><strong class="metric-value skeleton" id="metric-applications">000</strong><span class="metric-foot"><i></i>All locally prepared records</span></article>
      <article class="metric"><span class="metric-label">Confirmed submitted</span><strong class="metric-value skeleton" id="metric-submitted">000</strong><span class="metric-foot"><i></i>Human-confirmed only</span></article>
      <article class="metric"><span class="metric-label">Interview signals</span><strong class="metric-value skeleton" id="metric-interviews">000</strong><span class="metric-foot"><i></i>Interview and offer stages</span></article>
      <article class="metric"><span class="metric-label">Interview conversion</span><strong class="metric-value skeleton" id="metric-rate">00.0%</strong><span class="metric-foot"><i></i>Interviews ÷ submissions</span></article>
    </section>

    <section class="layout">
      <article class="panel">
        <div class="panel-head">
          <div><h2 class="panel-title">Application pipeline</h2><p class="panel-subtitle" id="updated">Loading local records…</p></div>
          <div class="toolbar"><input class="search" id="search" type="search" placeholder="Filter applications" aria-label="Filter applications"></div>
        </div>
        <div class="pipeline" id="pipeline" aria-label="Applications by status"></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Role key</th><th>Status</th><th>Prepared</th><th>Artifact</th></tr></thead>
            <tbody id="application-rows"></tbody>
          </table>
          <div class="empty" id="empty" hidden><div><strong>No applications yet</strong>Approved resume exports will appear here as prepared applications.</div></div>
        </div>
      </article>

      <aside class="panel">
        <div class="panel-head"><div><h2 class="panel-title">Candidate signal</h2><p class="panel-subtitle">Evidence used for grounded matching</p></div></div>
        <div class="profile-card" id="profile">
          <div class="profile-top"><div class="avatar skeleton">AI</div><div><h3 class="profile-name skeleton">Candidate profile</h3><p class="profile-headline skeleton">Loading profile data</p></div></div>
          <p class="section-label">Target roles</p><div id="targets"></div>
          <p class="section-label">Evidence keywords</p><div class="chips" id="skills"></div>
          <div class="boundary"><strong>Controlled by design.</strong> Resume and job content is sent to your configured Microsoft Foundry project for reasoning. Exports, browser actions, and approvals remain local.</div>
        </div>
      </aside>
    </section>
  </div>

  <script>
    const statusOrder = ["prepared", "submitted", "interview", "offer", "rejected", "withdrawn"];
    const statusLabels = { prepared: "Prepared", submitted: "Submitted", interview: "Interview", offer: "Offer", rejected: "Rejected", withdrawn: "Withdrawn" };
    let applications = [];

    const escapeHtml = (value) => String(value ?? "").replace(/[&<>'"]/g, character => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"})[character]);
    const formatDate = (value) => value ? new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(new Date(value)) : "—";
    const initials = (name) => String(name || "AI").split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join("").toUpperCase();
    const shortPath = (value) => String(value || "—").split(/[\\/]/).slice(-2).join("/");

    function renderMetrics(metrics) {
      const values = {
        "metric-applications": metrics.applications ?? 0,
        "metric-submitted": metrics.submitted ?? 0,
        "metric-interviews": metrics.interviews ?? 0,
        "metric-rate": `${((metrics.interview_conversion_rate ?? 0) * 100).toFixed(1)}%`
      };
      Object.entries(values).forEach(([id, value]) => { const element = document.getElementById(id); element.textContent = value; element.classList.remove("skeleton"); });
      document.getElementById("pipeline").innerHTML = statusOrder.map(status => `<div class="stage"><span class="stage-label">${statusLabels[status]}</span><strong>${metrics.by_status?.[status] ?? 0}</strong></div>`).join("");
    }

    function renderApplications(query = "") {
      const needle = query.trim().toLowerCase();
      const filtered = applications.filter(item => `${item.job_key} ${item.status} ${item.artifact_path}`.toLowerCase().includes(needle));
      const body = document.getElementById("application-rows");
      const empty = document.getElementById("empty");
      body.innerHTML = filtered.map(item => `<tr><td><span class="job-name">${escapeHtml(item.job_key)}</span><span class="job-meta">ID ${escapeHtml(item.id.slice(0, 10))}</span></td><td><span class="status ${escapeHtml(item.status)}">${escapeHtml(statusLabels[item.status] || item.status)}</span></td><td class="date">${formatDate(item.prepared_at)}</td><td><span class="job-meta" title="${escapeHtml(item.artifact_path)}">${escapeHtml(shortPath(item.artifact_path))}</span></td></tr>`).join("");
      empty.hidden = filtered.length > 0;
    }

    function renderProfile(profile) {
      const root = document.getElementById("profile");
      root.querySelector(".avatar").textContent = initials(profile.name);
      root.querySelector(".profile-name").textContent = profile.name || "Candidate";
      root.querySelector(".profile-headline").textContent = profile.headline || profile.location || "Profile ready for matching";
      root.querySelectorAll(".skeleton").forEach(element => element.classList.remove("skeleton"));
      document.getElementById("targets").innerHTML = (profile.target_titles || []).slice(0, 5).map(title => `<div class="target">${escapeHtml(title)}</div>`).join("") || `<div class="target">Add target roles to your profile</div>`;
      document.getElementById("skills").innerHTML = (profile.skills || []).slice(0, 18).map(skill => `<span class="chip">${escapeHtml(skill)}</span>`).join("") || `<span class="chip">No skills configured</span>`;
    }

    const humanize = value => String(value || "—").replaceAll("_", " ");
    const listItems = (items, fallback) => (items || []).map(item => `<li>${escapeHtml(item)}</li>`).join("") || `<li>${escapeHtml(fallback)}</li>`;

    function renderMatchAnalysis(result) {
      const analysis = result.match_analysis;
      if (!analysis) return;
      document.getElementById("analysis-role").textContent = analysis.target_role || result.match.target_role;
      const identity = analysis.role_identity || {};
      const domains = (identity.domains || []).join(", ");
      document.getElementById("analysis-identity").textContent = `${humanize(identity.track)} · ${humanize(identity.seniority)}${domains ? ` · ${domains}` : ""}`;
      const priorityCoverage = analysis.coverage?.by_priority || {};
      const categoryCoverage = analysis.coverage?.by_category || {};
      const coverageItems = [
        ["Overall", analysis.coverage?.overall],
        ...Object.entries(priorityCoverage).map(([name, value]) => [`Priority ${name}`, value]),
        ...Object.entries(categoryCoverage).map(([name, value]) => [humanize(name), value])
      ];
      document.getElementById("coverage-summary").innerHTML = coverageItems.map(([name, item]) => `<div class="coverage-row"><span>${escapeHtml(name)}</span><span class="coverage-bar"><i style="width:${Math.max(0, Math.min(100, Number(item?.coverage || 0)))}%"></i></span><strong>${escapeHtml(item?.coverage ?? 0)}%</strong></div>`).join("");
      document.getElementById("requirement-rows").innerHTML = (analysis.requirements || []).map(item => {
        const evidence = (item.source_evidence || []).map(source => `<div><strong>${escapeHtml(humanize(source.source))}</strong> · ${escapeHtml(source.locator)} — “${escapeHtml(source.quote)}”</div>`).join("") || "<span>None supplied</span>";
        return `<tr><td class="requirement-text">${escapeHtml(item.text)}</td><td>${escapeHtml(item.priority)}<br>${escapeHtml(humanize(item.category))}</td><td><span class="state ${escapeHtml(item.evidence_state)}">${escapeHtml(humanize(item.evidence_state))}</span></td><td class="evidence">${evidence}</td><td>${escapeHtml((item.placements || []).map(humanize).join(", ") || "omit")}</td></tr>`;
      }).join("") || `<tr><td colspan="5">No requirement analysis returned.</td></tr>`;
      document.getElementById("exact-tools").innerHTML = listItems((analysis.exact_tools || []).map(item => `${item.text}: ${humanize(item.evidence_state)}`), "No exact tools identified.");
      document.getElementById("unsupported-gaps").innerHTML = listItems((analysis.unsupported_gaps || []).map(item => `${item.priority} ${item.text}`), "No unsupported gaps.");
      document.getElementById("verifier-failures").innerHTML = listItems((result.verification?.findings || []).map(item => `${humanize(item.code)}: ${item.message}`), "Deterministic verifier passed.");
      const routing = result.routing || {};
      document.getElementById("routing-decision").textContent = humanize(routing.decision || result.status);
      const routingDetails = [
        `Model review ${routing.model_review_passed ? "passed" : "failed"}`,
        `verifier ${routing.deterministic_verifier_passed ? "passed" : "failed"}`,
        ...(routing.fixable_violations || []).map(item => `fixable: ${item}`),
        ...(routing.source_gaps || []).map(item => `source gap: ${item}`)
      ];
      document.getElementById("routing-checks").textContent = `${routingDetails.join("; ")}.`;
      document.getElementById("match-analysis").classList.add("visible");
    }

    function renderProfileFallback() {
      const root = document.getElementById("profile");
      root.querySelector(".avatar").textContent = "AI";
      root.querySelector(".profile-name").textContent = "Profile not configured";
      root.querySelector(".profile-headline").textContent = "Create data/profile.json to enable evidence matching";
      root.querySelectorAll(".skeleton").forEach(element => element.classList.remove("skeleton"));
      document.getElementById("targets").innerHTML = `<div class="target">Awaiting local profile</div>`;
      document.getElementById("skills").innerHTML = `<span class="chip">Local only</span>`;
    }

    let preferencePair = null;
    document.querySelectorAll('[data-preference]').forEach(button => button.addEventListener('click', () => {
      if (!preferencePair) return;
      const {job, previous, final} = preferencePair;
      const preferFinal = button.dataset.preference === 'final';
      const record = {prompt: job, chosen: preferFinal ? final : previous, rejected: preferFinal ? previous : final};
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(record) + '\\n'], {type: 'application/jsonl'}));
      link.download = 'private-resume-preference.jsonl';
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 0);
    }));

    async function generateResume(event) {
      event.preventDefault();
      const form = event.currentTarget;
      const button = document.getElementById("generate");
      const status = document.getElementById("generation-status");
      const error = document.getElementById("error");
      error.classList.remove("visible");
      button.disabled = true;
      status.classList.add("busy");
      status.textContent = "Preparing your JD-based resume…";
      try {
        preferencePair = null;
        document.getElementById('preference-panel').hidden = true;
        document.getElementById('previous-version').textContent = '';
        const inputs = new FormData(form);
        const response = await fetch("/api/generate", { method: "POST", body: inputs });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || "Resume generation failed.");
        const result = payload.result;
        const targetRole = result.target_role || result.match?.target_role || "";
        document.getElementById("target-role").textContent = targetRole ? `Target role: ${targetRole}` : "";
        document.getElementById("target-role").hidden = !targetRole;
        document.getElementById("resume-output").textContent = result.resume_markdown;
        if (result.previous_resume && result.previous_resume !== result.resume_markdown) {
          preferencePair = {job: inputs.get('job_description'), previous: result.previous_resume, final: result.resume_markdown};
          document.getElementById('previous-version').textContent = result.previous_resume;
          document.getElementById('preference-panel').hidden = false;
        }
        document.querySelectorAll(".download-resume").forEach(element => { element.disabled = false; });
        const coreGaps = document.getElementById("core-stack-gaps");
        coreGaps.hidden = !result.core_stack_gaps?.length;
        coreGaps.innerHTML = (result.core_stack_gaps || []).map(gap => `<li><strong>Core stack:</strong> ${escapeHtml(gap)}</li>`).join("");
        document.getElementById("diagnostics-panel").hidden = !result.diagnostics;
        document.getElementById("diagnostics-output").textContent = result.diagnostics ? JSON.stringify(result.diagnostics, null, 2) : "";
        document.getElementById("review-score").textContent = result.review?.score ?? "—";
        document.getElementById("review-verdict").textContent = result.review ? `${result.review.verdict.toUpperCase()} · ${result.status.replaceAll("_", " ")}` : "JD-based resume ready for local review.";
        document.getElementById("review-findings").innerHTML = result.review ? listItems([...new Set([...(result.review.off_target_passages || []).map(text => `Remove or refocus: ${text}`), ...(result.review.findings || []), ...result.review.revision_instructions])], "No material findings.") : "";
        document.getElementById("jd-match-score").textContent = result.job_match_percent == null ? "" : `Resume coverage of JD requirements: ${result.job_match_percent}%`;
        document.getElementById("jd-requirements").innerHTML = (result.review?.requirements || []).map(item => `<li><strong>${escapeHtml(item.requirement)}</strong> (${escapeHtml(item.priority)}, ${escapeHtml(item.coverage)}): ${escapeHtml(item.reason)}</li>`).join("");
        document.getElementById("match-analysis").classList.remove("visible");
        renderMatchAnalysis(result);
        document.getElementById("result-status").textContent = result.requires_local_approval ? "Generated · local approval required" : "Generated";
        document.getElementById("result").classList.add("visible");
        document.getElementById("result").scrollIntoView({ behavior: "smooth", block: "start" });
        status.textContent = "Resume generated. Review every claim before any local action.";
      } catch (reason) {
        error.textContent = reason instanceof Error ? reason.message : "Unable to generate the resume.";
        error.classList.add("visible");
        status.textContent = "Generation did not complete.";
      } finally {
        button.disabled = false;
        status.classList.remove("busy");
      }
    }

    async function load() {
      const error = document.getElementById("error");
      error.classList.remove("visible");
      try {
        const [metricsResponse, applicationsResponse, profileResponse] = await Promise.all([fetch("/api/metrics"), fetch("/api/applications"), fetch("/api/profile")]);
        if (!metricsResponse.ok || !applicationsResponse.ok) throw new Error("The local data API did not respond successfully.");
        const metrics = await metricsResponse.json();
        applications = await applicationsResponse.json();
        renderMetrics(metrics);
        renderApplications(document.getElementById("search").value);
        document.getElementById("updated").textContent = `${applications.length} records · refreshed ${new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date())}`;
        if (profileResponse.ok) renderProfile(await profileResponse.json()); else renderProfileFallback();
      } catch (reason) {
        error.textContent = reason instanceof Error ? reason.message : "Unable to load dashboard data.";
        error.classList.add("visible");
      }
    }

    document.getElementById("search").addEventListener("input", event => renderApplications(event.target.value));
    document.getElementById("refresh").addEventListener("click", load);
    document.getElementById("generate-form").addEventListener("submit", generateResume);
    document.getElementById("copy-resume").addEventListener("click", async () => {
      await navigator.clipboard.writeText(document.getElementById("resume-output").textContent);
      document.getElementById("copy-resume").textContent = "Copied";
    });
    document.querySelectorAll(".download-resume").forEach(button => button.addEventListener("click", async () => {
      const error = document.getElementById("error");
      error.classList.remove("visible");
      try {
        const format = button.dataset.format;
        const response = await fetch(`/api/download/${format}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ markdown: document.getElementById("resume-output").textContent })
        });
        if (!response.ok) {
          const payload = await response.json().catch(() => ({}));
          throw new Error(payload.detail || `${format.toUpperCase()} download failed.`);
        }
        const link = document.createElement("a");
        link.href = URL.createObjectURL(await response.blob());
        link.download = `tailored-resume.${format}`;
        link.click();
        URL.revokeObjectURL(link.href);
      } catch (reason) {
        error.textContent = reason instanceof Error ? reason.message : "Resume download failed.";
        error.classList.add("visible");
      }
    }));
    load();
  </script>
</body>
</html>
"""


async def _resume_input_text(resume_text: str, resume_file: UploadFile | None) -> str:
    pasted = resume_text.strip()
    if resume_file is None or not resume_file.filename:
        if not pasted:
            raise HTTPException(status_code=422, detail="Paste a resume or upload a resume file.")
        if len(pasted) > _MAX_TEXT_CHARACTERS:
            raise HTTPException(status_code=413, detail="Resume text is too large.")
        return pasted

    suffix = Path(resume_file.filename).suffix.casefold()
    if suffix not in SUPPORTED_INPUTS:
        raise HTTPException(
            status_code=422,
            detail="Resume must be a TXT, Markdown, DOCX, or PDF file.",
        )
    content = await resume_file.read(_MAX_INPUT_BYTES + 1)
    if len(content) > _MAX_INPUT_BYTES:
        raise HTTPException(status_code=413, detail="Resume file must be 5 MB or smaller.")
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(delete=False, suffix=suffix) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
        extracted = await asyncio.to_thread(read_resume, temporary_path)
    except Exception as error:
        raise HTTPException(status_code=422, detail="Could not read the uploaded resume.") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    if not extracted.strip():
        raise HTTPException(status_code=422, detail="The uploaded resume did not contain readable text.")
    extracted = extracted.strip()
    if len(extracted) > _MAX_TEXT_CHARACTERS:
        raise HTTPException(status_code=413, detail="Extracted resume text is too large.")
    return extracted


def create_app(
    store: SQLiteApplicationStore,
    profile_repository: CandidateProfileRepository | None = None,
    resume_generator: ResumeGenerator | None = None,
) -> FastAPI:
    app = FastAPI(title="Job Apply AI")
    generator = resume_generator or FoundryResumeGenerator()

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return _dashboard_html()

    @app.get("/api/profile")
    def profile() -> dict[str, object]:
        if profile_repository is None or not profile_repository.path.exists():
            raise HTTPException(status_code=404, detail="Candidate profile not configured.")
        return profile_repository.export_dict()

    @app.get("/api/applications")
    def applications() -> list[dict[str, object]]:
        return [item.model_dump(mode="json") for item in store.list_applications()]

    @app.post("/api/generate", response_model=GenerationResponse)
    async def generate_resume(
        resume_text: str = Form(default=""),
        job_description: str = Form(...),
        resume_file: UploadFile | None = File(default=None),
        diagnostics: bool = Form(default=False),
    ) -> GenerationResponse:
        job_text = job_description.strip()
        if len(job_text) > _MAX_TEXT_CHARACTERS:
            raise HTTPException(status_code=413, detail="Job description is too large.")
        if len(job_text) < 40:
            raise HTTPException(
                status_code=422,
                detail="Add a job description with at least 40 characters.",
            )
        source_resume = await _resume_input_text(resume_text, resume_file)
        if len(source_resume) < 40:
            raise HTTPException(
                status_code=422,
                detail="Add a resume with at least 40 characters.",
            )
        try:
            if diagnostics:
                if not isinstance(generator, FoundryResumeGenerator):
                    raise HTTPException(status_code=422, detail="Diagnostics are unavailable for this generator.")
                result = await generator.generate(source_resume, job_text, diagnostics=True)
            else:
                result = await generator.generate(source_resume, job_text)
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(
                status_code=502,
                detail="Resume generation failed. Check the local Foundry configuration and try again.",
            ) from error
        return GenerationResponse(result=result, source="foundry")

    @app.post("/api/download/{format}")
    async def download_resume(format: str, request: OdtDownloadRequest) -> Response:
        exporters = {
            "docx": (export_markdown_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            "pdf": (export_markdown_pdf, "application/pdf"),
        }
        if format not in exporters:
            raise HTTPException(status_code=404, detail="Unsupported download format.")
        markdown = request.markdown.strip()
        if not markdown:
            raise HTTPException(status_code=422, detail="Generate a resume before downloading it.")
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(delete=False, suffix=f".{format}") as temporary:
                temporary_path = Path(temporary.name)
            exporter, media_type = exporters[format]
            await asyncio.to_thread(exporter, markdown, temporary_path)
            content = temporary_path.read_bytes()
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="tailored-resume.{format}"'},
        )

    @app.get("/api/metrics")
    def metrics() -> dict[str, object]:
        applications = store.list_applications()
        statuses = Counter(item.status.value for item in applications)
        submitted = store.count_submitted()
        interviewed = sum(
            item.status in {ApplicationStatus.INTERVIEW, ApplicationStatus.OFFER}
            for item in applications
        )
        return {
            "applications": len(applications),
            "submitted": submitted,
            "interviews": interviewed,
            "interview_conversion_rate": interviewed / submitted if submitted else 0.0,
            "by_status": dict(statuses),
        }

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Job Apply AI dashboard.")
    parser.add_argument("--database", default="data/job_apply.db")
    parser.add_argument("--profile", default="data/profile.json")
    args = parser.parse_args()
    store = SQLiteApplicationStore(Path(args.database))
    profile = CandidateProfileRepository(Path(args.profile))
    uvicorn.run(create_app(store, profile), host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
