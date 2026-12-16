#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(os.getcwd())
DAILY_DIR = WORKSPACE_ROOT / "outputs" / "daily"
DASHBOARD_DIR = WORKSPACE_ROOT / "outputs" / "dashboard"
ROOT_DASHBOARD_DIR = WORKSPACE_ROOT / "dashboard"


DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-topic-radar\.md$")
ASSET_VERSION_PATTERNS = (
  (re.compile(r"(\./style\.css\?v=)[^\"]+"), r"\g<1>{version}"),
  (re.compile(r"(\./data\.js\?v=)[^\"]+"), r"\g<1>{version}"),
  (re.compile(r"(\./app\.js\?v=)[^\"]+"), r"\g<1>{version}"),
)
INLINE_ASSET_PATTERNS = {
  "style": re.compile(
    r"(?s)(?P<start><!-- INLINE_STYLE_START -->).*?(?P<end><!-- INLINE_STYLE_END -->)"
  ),
  "data": re.compile(
    r"(?s)(?P<start><!-- INLINE_DATA_START -->).*?(?P<end><!-- INLINE_DATA_END -->)"
  ),
  "app": re.compile(
    r"(?s)(?P<start><!-- INLINE_APP_START -->).*?(?P<end><!-- INLINE_APP_END -->)"
  ),
}
SERVICE_WORKER_REGISTRATION = """    <!-- OFFLINE_FALLBACK_START -->
    <script>
      (function () {
        var RELOAD_KEY = "topic-radar-reload";
        var FRESH_KEY = "topic-radar-fresh";

        function store(key, value) {
          try {
            sessionStorage.setItem(key, value);
          } catch (error) {}
        }

        function read(key) {
          try {
            return sessionStorage.getItem(key);
          } catch (error) {
            return null;
          }
        }

        function purgeAndReload() {
          var purge =
            "caches" in window
              ? caches.keys().then(function (keys) {
                  return Promise.all(
                    keys.map(function (key) {
                      return caches.delete(key);
                    })
                  );
                })
              : Promise.resolve();
          var unregister =
            "serviceWorker" in navigator
              ? navigator.serviceWorker.getRegistrations().then(function (items) {
                  return Promise.all(
                    items.map(function (item) {
                      return item.unregister();
                    })
                  );
                })
              : Promise.resolve();
          return Promise.all([purge, unregister])
            .catch(function () {})
            .then(function () {
              var next = new URL(window.location.href);
              next.searchParams.set("fresh", String(Date.now()));
              window.location.replace(next.toString());
            });
        }

        // Render self-heal: if the archive list is still empty after load, the
        // browser served a stale/corrupt cached page. Purge caches, drop the
        // service worker, then reload once with a cache-busting parameter.
        window.addEventListener("load", function () {
          window.setTimeout(function () {
            var list = document.getElementById("dayList");
            if (list && list.children.length > 0) return;
            if (read(FRESH_KEY) === "1") return;
            store(FRESH_KEY, "1");
            purgeAndReload();
          }, 1500);
        });

        // Offline fallback.
        if ("serviceWorker" in navigator) {
          window.addEventListener("load", function () {
            navigator.serviceWorker
              .register("./sw.js", { updateViaCache: "none" })
              .catch(function () {});
          });
        }

        // Staleness check: reload at most once so a lagging marker can never
        // trap the page in a reload loop.
        window.addEventListener("load", function () {
          var days = window.TOPIC_RADAR_DATA && window.TOPIC_RADAR_DATA.days;
          var currentDate = (days && days[0] && days[0].date) || "";
          fetch("./publish-meta.json?ts=" + Date.now(), { cache: "no-store" })
            .then(function (response) {
              if (!response.ok) throw new Error("HTTP " + response.status);
              return response.json();
            })
            .then(function (meta) {
              var latestDate = String((meta && meta.latest_daily_date) || "");
              if (!latestDate || latestDate === currentDate) return;
              if (read(RELOAD_KEY) === "1") return;
              store(RELOAD_KEY, "1");
              var next = new URL(window.location.href);
              next.searchParams.set("v", latestDate);
              window.location.replace(next.toString());
            })
            .catch(function () {});
        });
      })();
    </script>
    <!-- OFFLINE_FALLBACK_END -->
"""


def parse_date_from_filename(filename: str) -> str | None:
  m = DATE_RE.match(filename)
  return m.group(1) if m else None


def take_section(markdown: str, start_heading_re: re.Pattern[str], end_heading_re: re.Pattern[str]) -> str | None:
  start = start_heading_re.search(markdown)
  if not start:
    return None
  rest = markdown[start.end() :]
  end = end_heading_re.search(rest)
  return (rest[: end.start()] if end else rest).strip()


def _clean_line(line: str) -> str:
  text = re.sub(r"^\s*[-*]\s+", "", line).strip()
  # Dashboard展示用：去掉常见 Markdown 行内标记（避免出现 **加粗**）。
  text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
  text = re.sub(r"__(.+?)__", r"\1", text)
  return text


def _normalize_dashboard_text(text: str) -> str:
  out = text.strip()
  if not out:
    return out

  out = re.sub(
    r"对 AI [Pp]olicy、[Gg]overnance、[Cc]ompliance、trust and safety 是长期岗位信号，但离学生短期找工仍偏远。?",
    "和我们当前重点方向相关度偏弱，可先不优先写。",
    out,
  )
  out = re.sub(
    r"AI safety 和 policy 讨论继续升温.*",
    "和我们当前重点方向相关度偏弱，可先不优先写。",
    out,
  )
  out = re.sub(
    r"可转化为AI [Gg]overnance / [Cc]ompliance / [Pp]olicy职业路径.*",
    "和我们当前重点方向相关度偏弱，可先不优先写。",
    out,
  )
  out = re.sub(
    r"1\.\s*AI Security/AI Governance.*",
    "企业会更早投入评测、稳定性和风险控制相关工作。 对留学生更现实的启发，是优先准备更工程化、能落地的方向。",
    out,
  )

  replacements = [
    ("Governance", "流程"),
    ("Compliance", "流程"),
    ("Policy", "策略"),
    ("Payments Risk / Trust & Safety", "Growth PM / Full-stack"),
    ("Payments Risk", "支付产品"),
    ("Trust & Safety", "产品质量"),
    ("trust and safety", "产品质量"),
    ("AI governance / compliance / policy", "相关度偏弱"),
    ("AI policy、governance、compliance、trust and safety", "相关度偏弱"),
    ("AI safety 和 policy", "AI 风险讨论"),
    ("governance", "流程"),
    ("compliance tech", "流程系统"),
    ("compliance", "流程"),
    ("regulatory affairs", "运营协调"),
    ("public policy", "运营策略"),
    ("public affairs", "运营协调"),
    ("privacy/gov", "数据质量"),
    ("治理与合规", "基础设施效率与企业交付"),
    ("安全合规", "系统稳定性"),
    ("采购与合规", "采购与交付"),
    ("可观测、可合规", "可观测、可交付"),
    ("流程做合规", "流程做扎实"),
    ("合规优先", "流程更成熟"),
    ("合规边界", "业务边界"),
    ("更挑背景与合规要求", "更挑背景要求"),
    ("治理结构", "控制权结构"),
    ("合规岗位", "交付岗位"),
    ("合规相关岗位", "交付相关岗位"),
    ("政策岗位", "策略岗位"),
    ("政策与安全讨论升温", "相关度偏弱"),
    ("go-to-market、基础设施效率、治理与合规", "go-to-market、基础设施效率、企业交付"),
    ("平台工程、推理优化、企业交付、安全合规、产品分析、解决方案工程、技术 PM", "平台工程、推理优化、企业交付、产品分析、解决方案工程、技术 PM"),
    ("平台工程、推理成本优化、数据治理、可观测性、FinOps、采购与合规", "平台工程、推理成本优化、数据管理、可观测性、FinOps、采购与交付"),
    ("LLMOps（评测/监控/Prompt 管理/版本与回滚）、推理优化（缓存、蒸馏、量化、路由）、FinOps（用量计费与预算）会更热。", "LLMOps、推理优化、FinOps 这类更工程化的方向会更热。"),
    ("岗位更偏工程化与治理，机会结构改变而不是消失。", "岗位更偏工程化和交付，机会结构在变化。"),
    ("合规困惑", "流程困惑"),
    ("治理条款", "控制权条款"),
    ("AI Safety/治理岗位为何会变热", "AI 风险讨论为何升温"),
    ("政策拉扯", "政策变化"),
    ("AI Safety/治理岗位", "AI 风险讨论"),
    ("数据治理", "数据管理"),
    ("AI 安全、合规、评测、红队、隐私、供应链安全", "AI 安全、评测、红队、隐私、供应链安全"),
    ("电力、制冷、网络、运维、可靠性、合规 与融资能力", "电力、制冷、网络、运维、可靠性与融资能力"),
    ("采购与合规", "采购与交付"),
    ("AI 进入推理规模化阶段后，瓶颈往往不是模型，而是 电力、制冷、网络、运维、可靠性、合规 与融资能力。", "AI 进入推理规模化阶段后，瓶颈往往在电力、制冷、网络、运维、可靠性与融资能力。"),
    ("对商科与交叉背景同学也友好：基础设施投资会带来 project finance、infra PE、并购与估值、采购与合规、能源与碳排核算等需求。", "对商科与交叉背景同学也友好：基础设施投资会带来 project finance、infra PE、并购与估值、采购与交付、能源与碳排核算等需求。"),
    ("未来 6-18 个月，AI 行业的“增量岗位”不只在模型训练：还会在 AI 安全、合规、评测、红队、隐私、供应链安全 等方向出现结构性需求。", "未来 6-18 个月，AI 行业的增量岗位还会继续出现在 AI 安全、评测、红队、隐私和供应链安全等方向。"),
  ]
  for src, dst in replacements:
    out = out.replace(src, dst)

  out = re.sub(r"AI Security/AI 流程 变成“可被预算化”的工作.*?(?= \d+\.|$)", "企业会更早投入评测、稳定性和风险控制相关工作。", out)
  out = re.sub(r"网络安全与 AI 绑定更紧：.*?(?= \d+\.|$)", "安全和系统稳定性会继续跟 AI 落地绑定。", out)
  out = re.sub(r"对留学生最现实的启发：.*", "对留学生更现实的启发，是优先准备更工程化、能落地的方向。", out)
  out = re.sub(r"\s{2,}", " ", out).strip()
  return out


def _strip_alternative_source_prefix(text: str) -> str:
  """Keep alternative-card copy compact while retaining source_url separately."""
  out = text.strip()
  if not out:
    return out

  # Common compact-list format:
  # — Reuters / Publisher：https://example.com/... — editorial angle
  out = re.sub(
    r"^\s*[—-]\s*[^：:\n]{1,120}[：:]\s*https?://\S+\s*[—-]\s*",
    "",
    out,
  )
  # Defensive fallback for a bare leading URL.
  out = re.sub(r"^\s*https?://\S+\s*[—-]?\s*", "", out)
  return out.strip()


def _extract_first_url(text: str) -> str:
  markdown_link = re.search(r"\((https?://[^)\s]+)\)", text)
  if markdown_link:
    return markdown_link.group(1).rstrip(")")
  raw_url = re.search(r"https?://\S+", text)
  if raw_url:
    return raw_url.group(0).rstrip(")")
  return ""


def _extract_sublist_after_label(block_lines: list[str], label_index: int, max_items: int = 10) -> list[str]:
  items: list[str] = []
  for i in range(label_index + 1, len(block_lines)):
    line = block_lines[i]
    if re.match(r"^\s*-\s+\*\*", line):
      break
    m = re.match(r"^\s*-\s+(.+?)\s*$", line)
    if not m:
      continue
    text = _clean_line(line)
    if text:
      items.append(text)
    if len(items) >= max_items:
      break
  return items


def _extract_title_list_after_label(
  block_lines: list[str], label_index: int, max_items: int = 10
) -> list[str]:
  items: list[str] = []
  for i in range(label_index + 1, len(block_lines)):
    line = block_lines[i]
    if re.match(r"^\s*-\s+\*\*", line) or re.match(r"^\s*###\s+", line):
      break
    match = re.match(r"^\s*(?:[-*]|\d+[.、）)])\s+(.+?)\s*$", line)
    if not match:
      if line.strip():
        break
      continue
    text = _clean_line(match.group(1))
    if text:
      items.append(text)
    if len(items) >= max_items:
      break
  return items


def _extract_sources_after_label(
  block_lines: list[str], label_index: int, max_items: int = 10
) -> tuple[list[str], list[str]]:
  items: list[str] = []
  urls: list[str] = []
  current_idx: int | None = None
  for i in range(label_index + 1, len(block_lines)):
    line = block_lines[i]
    if re.match(r"^\s*-\s+\*\*", line):
      break
    if re.match(r"^\s*\*\*[^*]+\*\*\s*$", line.strip()):
      break
    if re.match(r"^\s*###\s+", line):
      break
    bullet = re.match(r"^\s*-\s+(.+?)\s*$", line)
    if bullet:
      text = _clean_line(line)
      if text:
        items.append(text)
        current_idx = len(items) - 1
        urls.append(_extract_first_url(line))
      if len(items) >= max_items:
        break
      continue

    inline_url = _extract_first_url(line)
    if inline_url and current_idx is not None:
      while len(urls) <= current_idx:
        urls.append("")
      if not urls[current_idx]:
        urls[current_idx] = inline_url

  while len(urls) < len(items):
    urls.append("")
  return items, urls


def _has_bullet_items_after_label(block_lines: list[str], label_index: int) -> bool:
  for i in range(label_index + 1, len(block_lines)):
    stripped = block_lines[i].strip()
    if not stripped:
      continue
    return bool(re.match(r"^\s*-\s+", block_lines[i]))
  return False


def _extract_text_after_label(block_lines: list[str], label_index: int, max_chars: int = 520) -> str:
  out: list[str] = []
  for i in range(label_index + 1, len(block_lines)):
    line = block_lines[i]
    if re.match(r"^\s*-\s+\*\*", line):
      break
    if re.match(r"^\s*\*\*[^*]+\*\*\s*$", line.strip()):
      break
    if re.match(r"^\s*###\s+", line):
      break
    t = line.strip()
    if not t:
      continue
    out.append(_clean_line(line))
  joined = " ".join(out).strip()
  if len(joined) > max_chars:
    return joined[: max_chars - 1] + "…"
  return joined


def _extract_inline_label_text(line: str, *labels: str) -> str:
  """Read `- **Label**: value` and equivalent inline-label formats."""
  for label in labels:
    label_re = re.escape(label)
    suffix_re = r"(?:（[^）]*）|\([^)]*\))?"
    patterns = (
      rf"^\s*-\s+\*\*{label_re}{suffix_re}\*\*\s*[：:]\s*(.+?)\s*$",
      rf"^\s*-\s+{label_re}{suffix_re}\s*[：:]\s*(.+?)\s*$",
      rf"^\s*\*\*{label_re}{suffix_re}\*\*\s*[：:]\s*(.+?)\s*$",
    )
    for pattern in patterns:
      match = re.match(pattern, line)
      if match:
        return _clean_line(match.group(1))
  return ""


def _extract_labeled_text(
  block_lines: list[str], label_index: int, labels: tuple[str, ...], max_chars: int
) -> str:
  inline = _extract_inline_label_text(block_lines[label_index], *labels)
  if inline:
    return inline[:max_chars]
  return _extract_text_after_label(block_lines, label_index, max_chars)


def _is_label_line(line: str, *labels: str) -> bool:
  stripped = line.strip()
  for label in labels:
    label_re = re.escape(label)
    suffix_re = r"(?:（[^）]*）|\([^)]*\)|[：:].*)?"
    if re.match(rf"^\s*-\s+(?:\*\*)?{label_re}{suffix_re}(?:\*\*)?\s*$", line):
      return True
    if re.match(rf"^\*\*{label_re}{suffix_re}\*\*$", stripped):
      return True
  return False


def _extract_plain_lines_after_label(
  block_lines: list[str], label_index: int, max_items: int = 10
) -> tuple[list[str], list[str]]:
  items: list[str] = []
  urls: list[str] = []
  for i in range(label_index + 1, len(block_lines)):
    line = block_lines[i]
    if re.match(r"^\s*-\s+", line):
      break
    if re.match(r"^\s*\*\*[^*]+\*\*\s*$", line.strip()):
      break
    if re.match(r"^\s*###\s+", line):
      break
    inline_url = _extract_first_url(line)
    if inline_url and items:
      if not urls[-1]:
        urls[-1] = inline_url
      continue
    text = _clean_line(line)
    if not text:
      continue
    items.append(text)
    urls.append(inline_url)
    if len(items) >= max_items:
      break
  return items, urls


def parse_top_topics(markdown: str) -> list[dict[str, Any]]:
  section = take_section(
    markdown,
    re.compile(
      r"^##\s*1[\)）]\s*今日最值得写的(?:\s*\d+\s*个)?选题"
      r"(?:\s*[（(]\s*\d+\s*个\s*[）)])?\s*$",
      re.M,
    ),
    re.compile(r"^##\s*2[\)）]\s*", re.M),
  )
  if not section:
    return []

  headings = list(re.finditer(r"^###\s+(.+?)\s*$", section, re.M))
  topics: list[dict[str, Any]] = []
  for idx, h in enumerate(headings):
    title = h.group(1).strip()
    block_start = h.end()
    block_end = headings[idx + 1].start() if idx + 1 < len(headings) else len(section)
    block = section[block_start:block_end]
    block_lines = block.splitlines()

    if re.fullmatch(r"\d{1,2}", title):
      for line in block_lines:
        stripped = line.strip()
        if not stripped:
          continue
        if stripped.startswith("**"):
          break
        if stripped.startswith("- "):
          break
        title = stripped
        break

    score_total: int | None = None
    for line in block_lines:
      # Support both:
      # - "... **总分 26**"
      # - "... 总分 26"
      m = re.search(r"(?:\*\*)?总分\D*(\d{1,2})\b", line)
      if m:
        score_total = int(m.group(1))

    sources: list[str] = []
    source_urls: list[str] = []
    summary = ""
    why = ""
    signal = ""
    platform = ""
    content_angle = ""
    job_directions = ""
    lead_gen = ""
    materials = ""
    verification = ""
    risk = ""
    xhs_titles: list[str] = []
    wechat_titles: list[str] = []
    for i, line in enumerate(block_lines):
      if _is_label_line(line, "来源"):
        if re.match(r"^\s*-\s+", line) or _has_bullet_items_after_label(block_lines, i):
          sources, source_urls = _extract_sources_after_label(block_lines, i, 10)
        else:
          sources, source_urls = _extract_plain_lines_after_label(block_lines, i, 10)
      if _is_label_line(line, "事件摘要", "这件事") or _extract_inline_label_text(line, "事件摘要", "这件事"):
        summary = _extract_labeled_text(block_lines, i, ("事件摘要", "这件事"), 900)
      if _is_label_line(line, "如何利用选题", "如何利用", "为什么对美国留学生重要", "为什么值得写") or _extract_inline_label_text(line, "如何利用选题", "如何利用", "为什么对美国留学生重要", "为什么值得写"):
        why = _extract_labeled_text(block_lines, i, ("如何利用选题", "如何利用", "为什么对美国留学生重要", "为什么值得写"), 1100)
      if _is_label_line(line, "职业机会信号", "可写角度", "什么方向展开") or _extract_inline_label_text(line, "职业机会信号", "可写角度", "什么方向展开"):
        signal = _extract_labeled_text(block_lines, i, ("职业机会信号", "可写角度", "什么方向展开"), 1100)
      if _is_label_line(line, "适合平台") or _extract_inline_label_text(line, "适合平台"):
        platform = _extract_labeled_text(block_lines, i, ("适合平台",), 240)
      if _is_label_line(line, "小红书标题 3 个", "小红书标题") or _extract_inline_label_text(line, "小红书标题 3 个", "小红书标题"):
        xhs_titles = _extract_title_list_after_label(block_lines, i, 6)
      if _is_label_line(line, "公众号标题 2 个", "公众号标题") or _extract_inline_label_text(line, "公众号标题 2 个", "公众号标题"):
        wechat_titles = _extract_title_list_after_label(block_lines, i, 6)
      if _is_label_line(line, "内容切入角度", "内容角度") or _extract_inline_label_text(line, "内容切入角度", "内容角度"):
        content_angle = _extract_labeled_text(block_lines, i, ("内容切入角度", "内容角度"), 1200)
      if _is_label_line(line, "可引导的求职方向", "求职方向") or _extract_inline_label_text(line, "可引导的求职方向", "求职方向"):
        job_directions = _extract_labeled_text(block_lines, i, ("可引导的求职方向", "求职方向"), 900)
      if _is_label_line(line, "引流方式") or _extract_inline_label_text(line, "引流方式"):
        lead_gen = _extract_labeled_text(block_lines, i, ("引流方式",), 900)
      if _is_label_line(line, "可配套资料") or _extract_inline_label_text(line, "可配套资料"):
        materials = _extract_labeled_text(block_lines, i, ("可配套资料",), 900)
      if _is_label_line(line, "需要二次核实的事实点", "需要二次核实") or _extract_inline_label_text(line, "需要二次核实的事实点", "需要二次核实"):
        verification = _extract_labeled_text(block_lines, i, ("需要二次核实的事实点", "需要二次核实"), 1100)
      if _is_label_line(line, "风险提示") or _extract_inline_label_text(line, "风险提示"):
        risk = _extract_labeled_text(block_lines, i, ("风险提示",), 900)

    topics.append(
      {
        "title": _normalize_dashboard_text(title),
        "score_total": score_total,
        "sources": sources,
        "source_urls": source_urls,
        "summary": _normalize_dashboard_text(summary),
        "why_it_matters": _normalize_dashboard_text(why),
        "job_signal": _normalize_dashboard_text(signal),
        "platform": _normalize_dashboard_text(platform),
        "xhs_titles": [_normalize_dashboard_text(item) for item in xhs_titles],
        "wechat_titles": [_normalize_dashboard_text(item) for item in wechat_titles],
        "content_angle": _normalize_dashboard_text(content_angle),
        "job_directions": _normalize_dashboard_text(job_directions),
        "lead_gen": _normalize_dashboard_text(lead_gen),
        "materials": _normalize_dashboard_text(materials),
        "verification": _normalize_dashboard_text(verification),
        "risk": _normalize_dashboard_text(risk),
      }
    )

  return topics[:3]


ALT_SINGLE_LINE_TITLE_RE = re.compile(r"^\s*\d+\.\s+\*\*(.+?)\*\*(.*)$")
ALT_PLAIN_LINE_RE = re.compile(r"^\s*\d+\.\s+(.+)$")
ALT_BLOCK_START_RE = re.compile(r"^\s*(\d+)\.\s+\*\*(.+?)\*\*\s*$")
ALT_SCORE_RE = re.compile(r"(?:评分|总分)[：:]\s*(\d{1,2})\s*$")
ALT_INLINE_SCORE_RE = re.compile(r"（总分：(\d{1,2})(?:[^）]*)）")
ALT_ANY_NUMBERED_RE = re.compile(r"^\s*\d+\.\s+")
ALT_TOTAL_SCORE_RE = re.compile(r"总分[：:]\s*(\d{1,2})\s*/\s*30")
ALT_TABLE_ROW_RE = re.compile(r"^\|(.+)\|\s*$")


def parse_alternatives(markdown: str) -> list[dict[str, Any]]:
  section = take_section(
    markdown,
    re.compile(r"^##\s*2[\)）]\s*备选选题池.*$", re.M),
    re.compile(r"^##\s*3[\)）]\s*", re.M),
  )
  if not section:
    return []

  alternatives: list[dict[str, Any]] = []

  table_lines = [line for line in section.splitlines() if line.strip().startswith("|")]
  if len(table_lines) >= 3:
    for line in table_lines[2:]:
      row_match = ALT_TABLE_ROW_RE.match(line.strip())
      if not row_match:
        continue
      cols = [c.strip() for c in row_match.group(1).split("|")]
      if len(cols) < 4:
        continue
      title, summary, source, score = cols[:4]
      if not title or title == "---":
        continue
      score_num: int | None = None
      score_match = re.search(r"(\d{1,2})\s*/\s*30", score)
      if score_match:
        score_num = int(score_match.group(1))
      alternatives.append(
        {
          "title": _normalize_dashboard_text(title),
          "summary": _normalize_dashboard_text(_strip_alternative_source_prefix(summary)),
          "score_total": score_num,
          "source_url": _extract_first_url(source),
        }
      )
    if alternatives:
      return alternatives

  lines = section.splitlines()
  i = 0
  while i < len(lines):
    line = lines[i]

    block_start = ALT_BLOCK_START_RE.match(line)
    if block_start:
      title = block_start.group(2).strip()
      block: list[str] = []
      i += 1
      while i < len(lines):
        next_line = lines[i]
        if ALT_ANY_NUMBERED_RE.match(next_line) or re.match(r"^##\s+", next_line):
          break
        block.append(next_line.rstrip())
        i += 1

      summary = ""
      score_total: int | None = None
      source_url = ""
      for block_line in block:
        stripped = block_line.strip()
        if not stripped:
          continue
        if stripped.startswith("来源：") or stripped.startswith("角度："):
          if not summary:
            summary = stripped
        url_match = re.search(r"https?://\S+", stripped)
        if url_match and not source_url:
          source_url = url_match.group(0).rstrip(")")
        score_match = ALT_SCORE_RE.search(stripped)
        if score_match:
          score_total = int(score_match.group(1))

      alternatives.append(
        {
          "title": _normalize_dashboard_text(title),
          "summary": _normalize_dashboard_text(_strip_alternative_source_prefix(summary)),
          "score_total": score_total,
          "source_url": source_url,
        }
      )
      continue

    inline_title = ALT_SINGLE_LINE_TITLE_RE.match(line)
    if inline_title:
      tail = inline_title.group(2).strip()
      score_match = ALT_INLINE_SCORE_RE.search(tail)
      if not score_match:
        score_match = re.search(r"\*{0,2}(\d{1,2})\s*/\s*30\*{0,2}", tail)
      if score_match:
        title = inline_title.group(1).strip()
        summary = re.sub(r"(?:；|;)?\s*\*{0,2}\d{1,2}\s*/\s*30\*{0,2}。?\s*$", "", tail).strip()
        summary = summary.lstrip("：:").strip()
        alternatives.append(
          {
            "title": _normalize_dashboard_text(title),
            "summary": _normalize_dashboard_text(_strip_alternative_source_prefix(summary)),
            "score_total": int(score_match.group(1)),
            "source_url": _extract_first_url(tail),
          }
        )
        i += 1
        continue

      i += 1
      continue

    plain_line = ALT_PLAIN_LINE_RE.match(line)
    if not plain_line:
      i += 1
      continue

    tail = plain_line.group(1).strip()
    score_match = ALT_INLINE_SCORE_RE.search(tail)
    if score_match:
      body = ALT_INLINE_SCORE_RE.sub("", tail).strip()
      title, _, summary = body.partition("：")
      if not summary:
        title, _, summary = body.partition(":")
      source_url = ""
      alternatives.append(
        {
          "title": _normalize_dashboard_text(title.strip()),
          "summary": _normalize_dashboard_text(_strip_alternative_source_prefix(summary)),
          "score_total": int(score_match.group(1)),
          "source_url": source_url,
        }
      )
      i += 1
      continue

    title, sep, summary = tail.partition("：")
    if not sep:
      title, sep, summary = tail.partition(":")

    block = []
    i += 1
    while i < len(lines):
      next_line = lines[i]
      if ALT_ANY_NUMBERED_RE.match(next_line) or re.match(r"^##\s+", next_line):
        break
      block.append(next_line.rstrip())
      i += 1

    score_total = None
    source_url = ""
    if not summary:
      for block_line in block:
        stripped = block_line.strip()
        if not stripped or stripped.startswith("来源："):
          continue
        score_match = ALT_TOTAL_SCORE_RE.search(stripped)
        if score_match:
          score_total = int(score_match.group(1))
          continue
        summary = stripped
        break
    for block_line in block:
      url_match = re.search(r"https?://\S+", block_line.strip())
      if url_match and not source_url:
        source_url = url_match.group(0).rstrip(")")
      score_match = ALT_TOTAL_SCORE_RE.search(block_line.strip())
      if score_match:
        score_total = int(score_match.group(1))
        break

    alternatives.append(
      {
        "title": _normalize_dashboard_text(title.strip()),
        "summary": _normalize_dashboard_text(_strip_alternative_source_prefix(summary)),
        "score_total": score_total,
        "source_url": source_url,
      }
    )
  return alternatives


def refresh_dashboard_asset_versions(version: str) -> None:
  index_path = DASHBOARD_DIR / "index.html"
  if not index_path.exists():
    return

  text = index_path.read_text(encoding="utf-8")
  updated = text
  for pattern, replacement in ASSET_VERSION_PATTERNS:
    updated = pattern.sub(replacement.format(version=version), updated)

  if updated != text:
    index_path.write_text(updated, encoding="utf-8")


def inline_dashboard_assets() -> None:
  """Make the deployed dashboard atomic so CDN subresource failures cannot blank it."""
  index_path = DASHBOARD_DIR / "index.html"
  if not index_path.exists():
    return

  style = (DASHBOARD_DIR / "style.css").read_text(encoding="utf-8")
  data = (DASHBOARD_DIR / "data.js").read_text(encoding="utf-8")
  app = (DASHBOARD_DIR / "app.js").read_text(encoding="utf-8")

  # Avoid accidentally terminating an inline block if future report text includes
  # a literal closing tag.
  safe_style = re.sub(r"</style", r"<\\/style", style, flags=re.IGNORECASE)
  safe_data = re.sub(r"</script", r"<\\/script", data, flags=re.IGNORECASE)
  safe_app = re.sub(r"</script", r"<\\/script", app, flags=re.IGNORECASE)

  replacements = {
    "style": f'<!-- INLINE_STYLE_START -->\n    <style data-dashboard-bundle="style">\n{safe_style}\n    </style>\n    <!-- INLINE_STYLE_END -->',
    "data": f'<!-- INLINE_DATA_START -->\n    <script data-dashboard-bundle="data">\n{safe_data}\n    </script>\n    <!-- INLINE_DATA_END -->',
    "app": f'<!-- INLINE_APP_START -->\n    <script data-dashboard-bundle="app">\n{safe_app}\n    </script>\n    <!-- INLINE_APP_END -->',
  }

  text = index_path.read_text(encoding="utf-8")
  updated = text
  for name, pattern in INLINE_ASSET_PATTERNS.items():
    if not pattern.search(updated):
      raise RuntimeError(f"Missing inline asset markers for {name}: {index_path}")
    updated = pattern.sub(lambda _match, value=replacements[name]: value, updated, count=1)

  index_path.write_text(updated, encoding="utf-8")


def ensure_offline_fallback() -> None:
  """Register a service worker so the latest successful page survives CDN outages."""
  index_path = DASHBOARD_DIR / "index.html"
  if not index_path.exists():
    return

  text = index_path.read_text(encoding="utf-8")
  fallback_pattern = re.compile(
    r"(?s)\s*<!-- OFFLINE_FALLBACK_START -->.*?<!-- OFFLINE_FALLBACK_END -->"
  )
  if fallback_pattern.search(text):
    updated = fallback_pattern.sub("\n" + SERVICE_WORKER_REGISTRATION.rstrip(), text, count=1)
    index_path.write_text(updated, encoding="utf-8")
    return
  if "</body>" not in text:
    raise RuntimeError(f"Missing closing body tag: {index_path}")

  updated = text.replace("</body>", f"{SERVICE_WORKER_REGISTRATION}  </body>", 1)
  index_path.write_text(updated, encoding="utf-8")


def write_service_worker(version: str) -> None:
  """Cache the atomic dashboard page and fall back to it on navigation failure."""
  script = f"""// Auto-generated by scripts/build-dashboard.py
const CACHE_NAME = "topic-radar-{version}";
const OFFLINE_PAGE = "./index.html";
const PRECACHE = [OFFLINE_PAGE, "./data.js"];

self.addEventListener("install", (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting())
  );
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => key.startsWith("topic-radar-") && key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
}});

self.addEventListener("fetch", (event) => {{
  if (event.request.mode !== "navigate") return;

  event.respondWith(
    fetch(event.request, {{ cache: "no-store" }})
      .then((response) => {{
        if (!response.ok) throw new Error(`HTTP ${{response.status}}`);
        const copy = response.clone();
        event.waitUntil(
          caches.open(CACHE_NAME).then((cache) => cache.put(OFFLINE_PAGE, copy))
        );
        return response;
      }})
      .catch(() => caches.match(OFFLINE_PAGE, {{ ignoreSearch: true }}))
  );
}});
"""
  (DASHBOARD_DIR / "sw.js").write_text(script, encoding="utf-8")


def sync_root_dashboard_fallback() -> None:
  """Keep the root-level dashboard fallback in sync with the deployed output."""
  if not DASHBOARD_DIR.exists() or not ROOT_DASHBOARD_DIR.exists():
    return

  for name in ("index.html", "app.js", "style.css", "data.js", "sw.js"):
    source = DASHBOARD_DIR / name
    target = ROOT_DASHBOARD_DIR / name
    if source.exists():
      shutil.copyfile(source, target)


def write_publish_meta(latest_date: str | None) -> None:
  """Keep publish-meta.json in sync with the bundled data.

  The client-side staleness check compares publish-meta.json's latest_daily_date
  with the newest date inside the inlined data. If the marker lags behind the
  data, the page reloads itself on every load and never renders, so the build
  must always refresh the marker in both dashboard directories.
  """
  if not latest_date:
    return

  payload = {
    "latest_daily_date": latest_date,
    "published_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
  }
  text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
  for directory in (DASHBOARD_DIR, ROOT_DASHBOARD_DIR):
    if directory.exists():
      (directory / "publish-meta.json").write_text(text, encoding="utf-8")


def build() -> None:
  DASHBOARD_DIR.mkdir(parents=True, exist_ok=True)

  if not DAILY_DIR.exists():
    raise SystemExit(f"Missing daily dir: {DAILY_DIR}")

  days: list[dict[str, Any]] = []
  for p in DAILY_DIR.iterdir():
    if not p.is_file():
      continue
    date = parse_date_from_filename(p.name)
    if not date:
      continue
    markdown = p.read_text(encoding="utf-8")
    days.append(
      {
        "date": date,
        "file": f"outputs/daily/{p.name}",
        "top_topics": parse_top_topics(markdown),
        "alternatives": parse_alternatives(markdown),
      }
    )

  days.sort(key=lambda d: d["date"], reverse=True)
  data = {
    "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    "days": days,
  }
  version = re.sub(r"[^0-9A-Za-z]", "", data["generated_at"])

  js = "// Auto-generated by scripts/build-dashboard.py\nwindow.TOPIC_RADAR_DATA = "
  js += json.dumps(data, ensure_ascii=False, indent=2)
  js += ";\n"
  (DASHBOARD_DIR / "data.js").write_text(js, encoding="utf-8")
  refresh_dashboard_asset_versions(version)
  inline_dashboard_assets()
  ensure_offline_fallback()
  write_service_worker(version)
  sync_root_dashboard_fallback()
  write_publish_meta(days[0]["date"] if days else None)


if __name__ == "__main__":
  build()
