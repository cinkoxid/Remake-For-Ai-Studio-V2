# -*- coding: utf-8 -*-
"""
VertexSwarmBuilder.py - Custom Multi-Agent Swarm Builder, Pre-Execution Cache Estimator,
and Official google-genai (3.6.1) + mcp (2.3.0) Execution Engine.
"""

import concurrent.futures
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import McpClientManager as mcm
import VertexAiMcpBridge as bridge
import VertexAtomicStore as vas
import VertexBillingTracker as tracker
import VertexSwarm as swarm_core

try:
    import VertexModelRegistry as registry
except ImportError:
    registry = None

CONFIG_DIR = vas.resolve_config_dir(__file__)
TEMPLATES_FILE = os.path.join(CONFIG_DIR, "swarm_builder_templates.json")
_templates_store = vas.get_store(TEMPLATES_FILE)

BUILDER_STATIC_SYSTEM_PROMPT = (
    "You are a specialist AI agent inside a structured multi-stage engineering pipeline. "
    "Follow all instructions accurately, ground your reasoning strictly in the provided <grounding_files>, "
    "<user_goal>, <upstream_outputs>, and any MCP tool outputs. Do not invent file paths or API signatures."
)


def _default_templates() -> Dict[str, Any]:
    return {
        "templates": [
            {
                "id": "tpl-3-model-cached-chain",
                "name": "3-Step Same-Model Cached Pipeline",
                "description": "Demonstrates maximum implicit context caching (up to 95% off) by keeping the same model, thinking level, and static prefix across all 3 sequential steps.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Analysis & Plan",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Architect",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "instruction": "Analyze the goal and attached context. Produce a concrete architecture and implementation plan.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            }
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Implementation",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Implementer",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "instruction": "Implement the solution based on the Architect's plan with complete, production-ready code.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                    {
                        "id": "stage_3",
                        "name": "Stage 3: Audit & Finalize",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_3_1",
                                "name": "Reviewer",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "instruction": "Review the implementation for bugs, edge cases, and regressions. Output the final verified deliverable.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "all_previous",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-parallel-dual-judge",
                "name": "Parallel Dual-Solver + Judge",
                "description": "Runs two different models concurrently in Stage 1, then synthesizes and verifies them in Stage 2 (shows why switching models breaks cache transfer).",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Parallel Solvers",
                        "execution": "parallel",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Solver A (Fast)",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "instruction": "Propose a clean, pragmatic solution to the goal.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                            {
                                "id": "node_1_2",
                                "name": "Solver B (Alternative)",
                                "model": "gemini-4-hydrogen",
                                "thinking_level": "HIGH",
                                "instruction": "Propose an alternative high-reliability solution and highlight trade-offs.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Synthesis Judge",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Judge",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "instruction": "Compare Solver A and Solver B outputs, resolve contradictions, and produce the final authoritative answer.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-mcp-learn-grounded",
                "name": "MCP-Grounded Research & Build",
                "description": "Stage 1 queries Microsoft Learn MCP for official docs; Stage 2 builds the implementation; Stage 3 audits it.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: MCP Docs Research",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Learn Researcher",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "goal": "Use Microsoft Learn MCP tools to gather official best practices and API constraints relevant to the user goal.",
                                "instruction": "Use Microsoft Learn MCP tools to gather official best practices and API constraints relevant to the user goal.",
                                "enable_search": False,
                                "mcp_servers": ["microsoft-learn"],
                                "input_mode": "goal_only",
                            }
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Builder",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Solution Builder",
                                "model": "gemini-3.8-flash",
                                "thinking_level": "HIGH",
                                "goal": "Build the complete deliverable strictly adhering to the official documentation retrieved in Stage 1.",
                                "instruction": "Build the complete deliverable strictly adhering to the official documentation retrieved in Stage 1.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-coding-v2",
                "name": "Coding V2 (Closed-Loop Pipeline)",
                "description": "6-phase closed-loop coding pipeline: Architect/Planner -> Implementer -> Independent Reviewer -> Final Verified Deliverable.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Architecture & Implementation Plan",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Lead Architect",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Analyze the requirements, attached files, and architecture. Produce a concrete file-by-file implementation plan and edge-case checklist.",
                                "instruction": "Analyze the requirements, attached files, and architecture. Produce a concrete file-by-file implementation plan and edge-case checklist.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            }
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Surgical Implementation",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Senior Implementer",
                                "model": "gemini-4-neon",
                                "thinking_level": "XHIGH",
                                "goal": "Write complete, production-ready code strictly following Stage 1 plan without placeholders or stubs.",
                                "instruction": "Write complete, production-ready code strictly following Stage 1 plan without placeholders or stubs.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "all_previous",
                            }
                        ],
                    },
                    {
                        "id": "stage_3",
                        "name": "Stage 3: Closed-Loop Audit & Synthesis",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_3_1",
                                "name": "Code Auditor & Verifier",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Audit the implementation for regressions, syntax/type bugs, security, and completeness. Deliver the final verified code.",
                                "instruction": "Audit the implementation for regressions, syntax/type bugs, security, and completeness. Deliver the final verified code.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "all_previous",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-debate-v2",
                "name": "Debate V2 (Dialectic Debate)",
                "description": "Parallel Pro Advocate vs Con Critic dialectic debate followed by a Moderator synthesis.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Parallel Pro vs Con Debate",
                        "execution": "parallel",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Pro Advocate",
                                "model": "gemini-4-neon",
                                "thinking_level": "HIGH",
                                "goal": "Present the strongest possible technical case, architecture, and benefits for the proposed approach.",
                                "instruction": "Present the strongest possible technical case, architecture, and benefits for the proposed approach.",
                                "enable_search": True,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                            {
                                "id": "node_1_2",
                                "name": "Con Critic",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Challenge assumptions, surface hidden risks, edge cases, scaling bottlenecks, and counter-arguments.",
                                "instruction": "Challenge assumptions, surface hidden risks, edge cases, scaling bottlenecks, and counter-arguments.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Moderator Synthesis",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Moderator",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Weigh Pro and Con arguments objectively, resolve trade-offs, and deliver a clear final recommendation.",
                                "instruction": "Weigh Pro and Con arguments objectively, resolve trade-offs, and deliver a clear final recommendation.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-ensemble-audit",
                "name": "Ensemble Audit (4-Phase Pre-Code)",
                "description": "4-phase No-Sycophancy Audit: Parallel Solvers (Neon XHIGH + Carbon HIGH) -> Web Verifier -> Cross-Auditor & Master Contract.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Parallel Independent Solvers",
                        "execution": "parallel",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Solver A (Neon)",
                                "model": "gemini-4-neon",
                                "thinking_level": "XHIGH",
                                "goal": "Independently analyze the problem and propose a rigorous solution and contract.",
                                "instruction": "Independently analyze the problem and propose a rigorous solution and contract.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                            {
                                "id": "node_1_2",
                                "name": "Solver B (Carbon)",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Independently analyze the problem from a different angle and surface constraints and data contracts.",
                                "instruction": "Independently analyze the problem from a different angle and surface constraints and data contracts.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "goal_only",
                            },
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Fact & Web Verifier",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Web Verifier",
                                "model": "gemini-4-neon",
                                "thinking_level": "HIGH",
                                "goal": "Verify claims, APIs, and constraints against live sources and identify contradictions between Solver A and B.",
                                "instruction": "Verify claims, APIs, and constraints against live sources and identify contradictions between Solver A and B.",
                                "enable_search": True,
                                "mcp_servers": [],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                    {
                        "id": "stage_3",
                        "name": "Stage 3: Master Contract Synthesis",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_3_1",
                                "name": "Master Auditor",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Produce the unified Master Implementation Contract, Decisions Needed, and verified architecture.",
                                "instruction": "Produce the unified Master Implementation Contract, Decisions Needed, and verified architecture.",
                                "enable_search": False,
                                "mcp_servers": [],
                                "input_mode": "all_previous",
                            }
                        ],
                    },
                ],
            },
            {
                "id": "tpl-pa-yaml-audit",
                "name": "PA YAML Audit (Microsoft Learn MCP)",
                "description": "4-phase Power Apps YAML & Business Logic Audit grounded in live Microsoft Learn MCP documentation.",
                "stages": [
                    {
                        "id": "stage_1",
                        "name": "Stage 1: Parallel MCP Discoverers",
                        "execution": "parallel",
                        "nodes": [
                            {
                                "id": "node_1_1",
                                "name": "Perf & Compiler Discoverer",
                                "model": "gemini-4-neon",
                                "thinking_level": "HIGH",
                                "goal": "Audit delegation, compiler errors (PA2108/PA2109/PA1001), and performance using Microsoft Learn MCP.",
                                "instruction": "Audit delegation, compiler errors (PA2108/PA2109/PA1001), and performance using Microsoft Learn MCP.",
                                "enable_search": False,
                                "mcp_servers": ["microsoft-learn"],
                                "input_mode": "goal_only",
                            },
                            {
                                "id": "node_1_2",
                                "name": "Logic & Security Discoverer",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Audit business logic, security, Dataverse schema alignment, and UX rules using Microsoft Learn MCP.",
                                "instruction": "Audit business logic, security, Dataverse schema alignment, and UX rules using Microsoft Learn MCP.",
                                "enable_search": False,
                                "mcp_servers": ["microsoft-learn"],
                                "input_mode": "goal_only",
                            },
                        ],
                    },
                    {
                        "id": "stage_2",
                        "name": "Stage 2: Adversarial Falsifier & Master Audit",
                        "execution": "sequential",
                        "nodes": [
                            {
                                "id": "node_2_1",
                                "name": "Adversarial Verifier & Synthesizer",
                                "model": "gemini-4-carbon",
                                "thinking_level": "HIGH",
                                "goal": "Falsify unverified claims against Microsoft Learn docs and produce a P0-P3 verified findings report with surgical fixes.",
                                "instruction": "Falsify unverified claims against Microsoft Learn docs and produce a P0-P3 verified findings report with surgical fixes.",
                                "enable_search": False,
                                "mcp_servers": ["microsoft-learn"],
                                "input_mode": "previous_stage",
                            }
                        ],
                    },
                ],
            },
        ]
    }


def list_templates() -> List[Dict[str, Any]]:
    data = _templates_store.read(_default_templates)
    saved = list(data.get("templates") or [])
    saved_ids = {t.get("id") for t in saved if isinstance(t, dict)}
    for bt in _default_templates().get("templates", []):
        if bt.get("id") not in saved_ids:
            saved.append(copy.deepcopy(bt))
    return saved


def save_template(template_obj: Dict[str, Any]) -> Dict[str, Any]:
    name = str(template_obj.get("name") or "").strip()
    if not name:
        raise ValueError("Template name is required.")
    stages = template_obj.get("stages") or []
    if not isinstance(stages, list) or not stages:
        raise ValueError("At least one stage is required.")

    tpl_id = str(template_obj.get("id") or "").strip() or f"tpl-{uuid.uuid4().hex[:8]}"
    clean_tpl = {
        "id": tpl_id,
        "name": name,
        "description": str(template_obj.get("description") or "").strip(),
        "stages": copy.deepcopy(stages),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    def _mutate(data: Dict[str, Any]) -> bool:
        tpls = data.setdefault("templates", [])
        for idx, existing in enumerate(tpls):
            if existing.get("id") == tpl_id:
                tpls[idx] = clean_tpl
                return True
        tpls.append(clean_tpl)
        return True

    _templates_store.transact(_mutate, _default_templates)
    return {"success": True, "template": clean_tpl, "templates": list_templates()}


def delete_template(template_id: str) -> Dict[str, Any]:
    def _mutate(data: Dict[str, Any]) -> bool:
        tpls = data.get("templates") or []
        data["templates"] = [t for t in tpls if t.get("id") != template_id]
        return True

    _templates_store.transact(_mutate, _default_templates)
    return {"success": True, "templates": list_templates()}


def _approx_tokens(text_or_chars: Any) -> int:
    if isinstance(text_or_chars, int):
        chars = max(0, text_or_chars)
    else:
        chars = len(str(text_or_chars or ""))
    return max(0, (chars + 3) // 4)


def _model_cache_profile(model_id: str, engine: str) -> Dict[str, Any]:
    if registry:
        spec = registry.get_model_spec(model_id)
        if not spec.supports_implicit_cache:
            return {
                "supports_caching": False,
                "family": spec.family,
                "min_tokens": 0,
                "discount_pct": 0,
                "trailing_recompute": 0,
            }
        return {
            "supports_caching": True,
            "family": spec.family,
            "min_tokens": spec.implicit_cache_min_tokens,
            "discount_pct": spec.cache_discount_pct,
            "trailing_recompute": 2050 if spec.family == "gemini-4" else 0,
        }
    m = (model_id or "").lower().strip()
    if m.startswith("gemma-"):
        return {
            "supports_caching": False,
            "family": "gemma-4",
            "min_tokens": 0,
            "discount_pct": 0,
            "trailing_recompute": 0,
        }
    if any(k in m for k in ("gemini-4", "neon", "carbon", "hydrogen", "argon")):
        return {
            "supports_caching": True,
            "family": "gemini-4",
            "min_tokens": 4096,
            "discount_pct": 95,
            "trailing_recompute": 2050,
        }
    if "2.5" in m:
        return {
            "supports_caching": True,
            "family": "gemini-2.5",
            "min_tokens": 2048,
            "discount_pct": 90,
            "trailing_recompute": 0,
        }
    return {
        "supports_caching": True,
        "family": "gemini-3",
        "min_tokens": 4096,
        "discount_pct": 90,
        "trailing_recompute": 0,
    }


def _opt_float(val: Any) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _opt_int(val: Any) -> Optional[int]:
    if val is None or str(val).strip() == "":
        return None
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _normalize_workflow(workflow_payload: Dict[str, Any]) -> Dict[str, Any]:
    goal = str(workflow_payload.get("user_goal") or workflow_payload.get("goal") or "").strip()
    title = str(workflow_payload.get("title") or "Custom Swarm Pipeline").strip()
    context_files = [str(f).strip() for f in (workflow_payload.get("context_files") or []) if str(f).strip()]
    custom_sys = str(workflow_payload.get("system_instruction") or "").strip()
    raw_stages = workflow_payload.get("stages") or []

    stages: List[Dict[str, Any]] = []
    for s_idx, st in enumerate(raw_stages):
        if not isinstance(st, dict):
            continue
        raw_nodes = st.get("nodes") or []
        if not raw_nodes:
            continue
        exec_mode = str(st.get("execution") or ("parallel" if len(raw_nodes) > 1 else "sequential")).lower().strip()
        if exec_mode not in ("parallel", "sequential"):
            exec_mode = "parallel" if len(raw_nodes) > 1 else "sequential"
        clean_nodes: List[Dict[str, Any]] = []
        for n_idx, nd in enumerate(raw_nodes):
            if not isinstance(nd, dict):
                continue
            mcp_srvs = [str(x).strip() for x in (nd.get("mcp_servers") or []) if str(x).strip()]
            raw_goal = str(nd.get("goal") or nd.get("instruction") or "Analyze the goal and deliver a high-quality response.").strip()
            raw_skill_prompt = str(nd.get("skill_prompt") or "").strip()
            raw_skill_name = str(nd.get("skill_name") or "").strip()
            raw_skill_id = str(nd.get("skill_id") or "").strip()

            model_id = str(nd.get("model") or "gemini-3.8-flash").strip()
            spec = registry.get_model_spec(model_id) if registry else None

            raw_search = bool(nd.get("enable_search", False))
            eff_search = bool(raw_search and (spec.supports_search_grounding if spec else True))
            raw_url_ctx = bool(nd.get("enable_url_context", nd.get("url_context", False)))
            eff_url_ctx = bool(raw_url_ctx and (spec.supports_url_context if spec else False))
            raw_code_exec = bool(nd.get("enable_code_execution", nd.get("code_execution", False)))
            eff_code_exec = bool(raw_code_exec and (spec.supports_code_execution if spec else False))

            has_any_tools = bool(mcp_srvs or eff_search or eff_url_ctx or eff_code_exec)
            raw_tl = str(nd.get("thinking_level") or "").upper().strip()
            eff_tl = registry.clamp_thinking_level(model_id, raw_tl or None, has_tools=has_any_tools) if registry else (raw_tl or "HIGH")

            raw_max_out = _opt_int(nd.get("max_output_tokens"))
            if spec:
                eff_max_out = max(1, min(raw_max_out, spec.max_output_tokens)) if (raw_max_out and raw_max_out > 0) else spec.default_output_tokens
            else:
                eff_max_out = raw_max_out if (raw_max_out and raw_max_out > 0) else 65536

            raw_temp = _opt_float(nd.get("temperature"))
            raw_top_p = _opt_float(nd.get("top_p"))
            raw_top_k = _opt_float(nd.get("top_k"))
            if registry:
                sampling = registry.resolve_sampling_params(
                    model_id,
                    temperature=raw_temp,
                    top_p=raw_top_p,
                    top_k=raw_top_k,
                    enable_search=eff_search,
                )
                eff_temp = sampling["temperature"]
                eff_top_p = sampling["top_p"]
                eff_top_k = sampling["top_k"]
            else:
                eff_temp, eff_top_p, eff_top_k = raw_temp, raw_top_p, raw_top_k

            raw_stops = nd.get("stop_sequences")
            if isinstance(raw_stops, str):
                eff_stops = [x.strip() for x in raw_stops.split(",") if x.strip()]
            elif isinstance(raw_stops, list):
                eff_stops = [str(x).strip() for x in raw_stops if str(x).strip()]
            else:
                eff_stops = []

            raw_auto_cont = nd.get("automatic_continuation")
            if raw_auto_cont is None:
                eff_auto_cont = True if (spec and spec.supports_long_decode and eff_max_out > 65536) else None
            else:
                eff_auto_cont = bool(raw_auto_cont)

            clean_nodes.append({
                "id": str(nd.get("id") or f"node_{s_idx + 1}_{n_idx + 1}"),
                "name": str(nd.get("name") or f"Agent {s_idx + 1}.{n_idx + 1}").strip(),
                "model": model_id,
                "thinking_level": eff_tl,
                "goal": raw_goal,
                "instruction": raw_goal,
                "skill_id": raw_skill_id,
                "skill_name": raw_skill_name,
                "skill_prompt": raw_skill_prompt,
                "enable_search": eff_search,
                "enable_url_context": eff_url_ctx,
                "enable_code_execution": eff_code_exec,
                "mcp_servers": mcp_srvs,
                "input_mode": str(nd.get("input_mode") or "previous_stage").strip(),
                "temperature": eff_temp,
                "top_p": eff_top_p,
                "top_k": eff_top_k,
                "seed": _opt_int(nd.get("seed")),
                "presence_penalty": _opt_float(nd.get("presence_penalty")),
                "frequency_penalty": _opt_float(nd.get("frequency_penalty")),
                "stop_sequences": eff_stops,
                "max_output_tokens": eff_max_out,
                "automatic_continuation": eff_auto_cont,
                "include_thoughts": bool(nd.get("include_thoughts", True)),
                "media_resolution": str(nd.get("media_resolution") or "MEDIA_RESOLUTION_UNSPECIFIED").strip().upper(),
                "response_mime_type": str(nd.get("response_mime_type") or "text/plain").strip(),
                "service_tier": str(nd.get("service_tier") or "STANDARD").strip().upper(),
            })
        if clean_nodes:
            stages.append({
                "id": str(st.get("id") or f"stage_{s_idx + 1}"),
                "name": str(st.get("name") or f"Stage {s_idx + 1}").strip(),
                "execution": exec_mode if len(clean_nodes) > 1 else "sequential",
                "nodes": clean_nodes,
            })

    return {
        "title": title,
        "user_goal": goal,
        "context_files": context_files,
        "system_instruction": custom_sys or BUILDER_STATIC_SYSTEM_PROMPT,
        "enable_checkpoints": bool(workflow_payload.get("enable_checkpoints", False)),
        "circuit_breaker_usd": float(workflow_payload.get("circuit_breaker_usd", 0.0) or 0.0),
        "stages": stages,
    }


def estimate_custom_swarm_cache(workflow_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Pre-execution context caching & cost estimator based on google-genai 3.6.1 / Gemini 4 & 3 rules:
    - Implicit caches are strictly per-model (switching models yields 0 cache hits).
    - Changing thinking_level or non-deferred tools invalidates the prefix.
    - Minimum floor: 4,096 tokens (Gemini 4 / Studio Gemini 3), 6,144 (Vertex 3.8/3.7/3.1-pro), 2,048 (Gemini 2.5).
    - Gemini 4 trailing 2,050-token recomputation window applies when delta < 2,050 tokens.
    """
    wf = _normalize_workflow(workflow_payload)
    engine = bridge.get_effective_engine()

    grounding_str = swarm_core.load_grounding_files(wf["context_files"], extra_text=wf["user_goal"])
    sys_tokens = _approx_tokens(wf["system_instruction"])
    files_tokens = _approx_tokens(grounding_str)
    goal_tokens = _approx_tokens(wf["user_goal"])
    shared_static_tokens = sys_tokens + files_tokens + goal_tokens

    # Lookup cached MCP server tool schema token sizes
    servers_map = {s["id"]: s for s in mcm.discover_mcp_servers(include_tools=True)}

    def _tools_info(
        mcp_ids: List[str],
        enable_search: bool,
        enable_url_context: bool = False,
        enable_code_execution: bool = False,
    ) -> Tuple[str, int]:
        sigs: List[str] = []
        tok_est = 0
        if mcp_ids:
            schema_chars = 0
            for sid in sorted(set(mcp_ids)):
                srv = servers_map.get(sid)
                if srv:
                    tools = (srv.get("tools") or [])[:128]
                    schema_chars += sum(len(str(t.get("description") or "")) + len(json.dumps(t.get("inputSchema") or {})) for t in tools)
            sigs.append(f"mcp:{','.join(sorted(set(mcp_ids)))}")
            tok_est += max(150, schema_chars // 4)
        if enable_search:
            sigs.append("google_search")
            tok_est += 120
        if enable_url_context:
            sigs.append("url_context")
            tok_est += 90
        if enable_code_execution:
            sigs.append("code_execution")
            tok_est += 90
        return ("+".join(sigs) if sigs else "none"), tok_est

    warmed_signatures: set = set()
    warmed_models: List[str] = []
    warmed_by_model: Dict[str, List[Tuple[str, str]]] = {}

    step_estimates: List[Dict[str, Any]] = []
    prev_stage_output_tokens = 0
    cumulative_output_tokens = 0

    total_est_input = 0
    total_est_cached = 0
    total_est_output = 0
    total_uncached_cost_dec = Decimal("0")
    total_cached_cost_dec = Decimal("0")
    total_ref_uncached_dec = Decimal("0")
    total_ref_cached_dec = Decimal("0")

    for s_idx, stage in enumerate(wf["stages"]):
        is_parallel = (stage["execution"] == "parallel" and len(stage["nodes"]) > 1)
        stage_new_warmed: List[Tuple[str, str, str]] = []
        stage_est_outputs = 0

        for n_idx, node in enumerate(stage["nodes"]):
            raw_model = node["model"]
            try:
                resolved_model = bridge.resolve_model_name(raw_model, engine=engine)
            except Exception:
                resolved_model = raw_model

            profile = _model_cache_profile(resolved_model, engine=engine)
            eff_thinking = "NONE" if profile["family"] == "gemma-4" else node["thinking_level"]
            tools_sig, tool_tokens = _tools_info(
                node["mcp_servers"],
                node["enable_search"],
                node.get("enable_url_context", False),
                node.get("enable_code_execution", False),
            )

            upstream_tokens = 0
            if s_idx > 0:
                if node["input_mode"] == "all_previous":
                    upstream_tokens = cumulative_output_tokens
                elif node["input_mode"] == "previous_stage":
                    upstream_tokens = prev_stage_output_tokens

            directive_tokens = _approx_tokens(node["instruction"]) + 120
            delta_tokens = upstream_tokens + directive_tokens
            est_input_tokens = shared_static_tokens + tool_tokens + delta_tokens
            est_output_tokens = 900 if not node["mcp_servers"] else 1400

            sig = (resolved_model, eff_thinking, tools_sig)
            est_cached = 0
            cache_status = "COLD"
            cache_reason = ""

            if not profile["supports_caching"]:
                cache_status = "UNSUPPORTED"
                cache_reason = f"{resolved_model} does not support Gemini context caching."
            elif est_input_tokens < profile["min_tokens"]:
                cache_status = "BELOW_FLOOR"
                cache_reason = (
                    f"Estimated input ({est_input_tokens:,} tok) is below {resolved_model}'s "
                    f"{profile['min_tokens']:,}-token minimum caching floor."
                )
            elif sig in warmed_signatures:
                cache_status = "HIT"
                prefix_eligible = shared_static_tokens + tool_tokens
                if profile["trailing_recompute"] > 0 and delta_tokens < profile["trailing_recompute"]:
                    est_cached = max(0, prefix_eligible - (profile["trailing_recompute"] - delta_tokens))
                    cache_reason = (
                        f"Same model & prefix hit ({profile['discount_pct']}% discount; "
                        f"Gemini 4 recomputes a trailing 2,050-token window)."
                    )
                else:
                    est_cached = min(prefix_eligible, est_input_tokens)
                    cache_reason = (
                        f"Same model & prefix hit from earlier stage ({profile['discount_pct']}% cached input discount)."
                    )
            else:
                if resolved_model in warmed_by_model:
                    prev_th, prev_tools = warmed_by_model[resolved_model][-1]
                    if prev_th != eff_thinking:
                        cache_reason = (
                            f"Thinking level changed ({prev_th} → {eff_thinking}) on {resolved_model}: "
                            "breaks 100% of prompt prefix."
                        )
                    elif prev_tools != tools_sig:
                        cache_reason = (
                            f"Tools/MCP configuration changed ({prev_tools} → {tools_sig}) on {resolved_model}: "
                            "tools serialize before system_instruction, invalidating prefix."
                        )
                    else:
                        cache_reason = "Prefix mismatch; warms new cache entry."
                elif warmed_models:
                    cache_reason = (
                        f"Model switched ({warmed_models[-1]} → {resolved_model}): "
                        "context caches are per-model and do NOT transfer across models."
                    )
                elif is_parallel:
                    cache_reason = (
                        f"Parallel cold start: concurrent Stage {s_idx + 1} nodes start before cache is populated; "
                        "subsequent stages with this model will hit."
                    )
                else:
                    cache_reason = (
                        f"Cold start (first {resolved_model} call): populates implicit cache for later stages."
                    )

            # Cost projection
            m_clean = tracker.normalize_model_name(resolved_model)
            rates = tracker._get_effective_rates(m_clean, prompt_tokens=est_input_tokens)
            cached_rate = rates.get("cached", rates["prompt"] * Decimal("0.25"))
            one_m = tracker.ONE_MILLION

            ref_uncached_dec = (
                (Decimal(est_input_tokens) / one_m) * rates["prompt"]
                + (Decimal(est_output_tokens) / one_m) * rates["candidate"]
            )
            uncached_in = max(0, est_input_tokens - est_cached)
            ref_cached_dec = (
                (Decimal(uncached_in) / one_m) * rates["prompt"]
                + (Decimal(est_cached) / one_m) * cached_rate
                + (Decimal(est_output_tokens) / one_m) * rates["candidate"]
            )

            if engine == "studio":
                step_uncached_dec = Decimal("0")
                step_cached_dec = Decimal("0")
            else:
                step_uncached_dec = ref_uncached_dec
                step_cached_dec = ref_cached_dec

            hit_pct = round((est_cached / est_input_tokens) * 100.0, 1) if est_input_tokens > 0 else 0.0
            step_estimates.append({
                "stage_index": s_idx + 1,
                "stage_name": stage["name"],
                "execution": stage["execution"],
                "node_id": node["id"],
                "node_name": node["name"],
                "model": resolved_model,
                "thinking_level": eff_thinking,
                "max_output_tokens": node.get("max_output_tokens"),
                "temperature": node.get("temperature"),
                "mcp_servers": node["mcp_servers"],
                "enable_search": bool(node["enable_search"]),
                "enable_url_context": bool(node.get("enable_url_context", False)),
                "enable_code_execution": bool(node.get("enable_code_execution", False)),
                "service_tier": node.get("service_tier", "STANDARD"),
                "est_input_tokens": est_input_tokens,
                "est_cached_tokens": est_cached,
                "est_output_tokens": est_output_tokens,
                "est_cache_hit_pct": hit_pct,
                "min_cache_floor": profile["min_tokens"],
                "cache_discount_pct": profile["discount_pct"],
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "est_uncached_cost_usd": float(step_uncached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
                "est_cached_cost_usd": float(step_cached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
                "ref_vertex_uncached_usd": float(ref_uncached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
                "ref_vertex_cached_usd": float(ref_cached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            })

            total_est_input += est_input_tokens
            total_est_cached += est_cached
            total_est_output += est_output_tokens
            total_uncached_cost_dec += step_uncached_dec
            total_cached_cost_dec += step_cached_dec
            total_ref_uncached_dec += ref_uncached_dec
            total_ref_cached_dec += ref_cached_dec
            stage_est_outputs += est_output_tokens

            if profile["supports_caching"] and est_input_tokens >= profile["min_tokens"]:
                if is_parallel:
                    stage_new_warmed.append(sig)
                else:
                    warmed_signatures.add(sig)
                    if resolved_model not in warmed_models:
                        warmed_models.append(resolved_model)
                    warmed_by_model.setdefault(resolved_model, []).append((eff_thinking, tools_sig))

        for sig in stage_new_warmed:
            warmed_signatures.add(sig)
            if sig[0] not in warmed_models:
                warmed_models.append(sig[0])
            warmed_by_model.setdefault(sig[0], []).append((sig[1], sig[2]))

        prev_stage_output_tokens = stage_est_outputs
        cumulative_output_tokens += stage_est_outputs

    overall_hit_pct = round((total_est_cached / total_est_input) * 100.0, 1) if total_est_input > 0 else 0.0
    savings_dec = max(Decimal("0"), total_uncached_cost_dec - total_cached_cost_dec)
    savings_pct = round((float(savings_dec) / float(total_uncached_cost_dec)) * 100.0, 1) if total_uncached_cost_dec > 0 else 0.0
    ref_savings_dec = max(Decimal("0"), total_ref_uncached_dec - total_ref_cached_dec)

    return {
        "engine": engine,
        "prefix_breakdown": {
            "system_tokens": sys_tokens,
            "files_tokens": files_tokens,
            "goal_tokens": goal_tokens,
            "shared_static_tokens": shared_static_tokens,
        },
        "steps": step_estimates,
        "summary": {
            "total_steps": len(step_estimates),
            "total_stages": len(wf["stages"]),
            "total_est_input_tokens": total_est_input,
            "total_est_cached_tokens": total_est_cached,
            "total_est_output_tokens": total_est_output,
            "overall_cache_hit_pct": overall_hit_pct,
            "est_uncached_cost_usd": float(total_uncached_cost_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            "est_cached_cost_usd": float(total_cached_cost_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            "est_savings_usd": float(savings_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            "est_savings_pct": savings_pct,
            "ref_vertex_uncached_usd": float(total_ref_uncached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            "ref_vertex_cached_usd": float(total_ref_cached_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
            "ref_vertex_savings_usd": float(ref_savings_dec.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)),
        },
    }


def _call_node_with_mcp_tools(
    model: str,
    prompt_text: str,
    system_instruction: str,
    thinking_level: str,
    temperature: Optional[float],
    mcp_servers: List[str],
    session_id: str,
    step_name: str,
    on_thought_chunk=None,
    max_tool_rounds: int = 8,
    *,
    enable_search: bool = False,
    enable_url_context: bool = False,
    enable_code_execution: bool = False,
    max_output_tokens: Optional[int] = None,
    top_p: Optional[float] = None,
    top_k: Optional[float] = None,
    seed: Optional[int] = None,
    presence_penalty: Optional[float] = None,
    frequency_penalty: Optional[float] = None,
    stop_sequences: Optional[List[str]] = None,
    media_resolution: Optional[str] = None,
    response_mime_type: Optional[str] = None,
    service_tier: Optional[str] = None,
    automatic_continuation: Optional[bool] = None,
    include_thoughts: bool = True,
) -> Dict[str, Any]:
    """
    Executes a single Custom Swarm node equipped with live MCP servers via
    google-genai 3.6.1 FunctionDeclaration tool loop (compatible with both Vertex AI & AI Studio),
    combining optional built-in tools (Google Search, URL Context, Code Execution) and
    preserving FunctionResponse.id + thought signatures across turns.
    """
    from google.genai import types

    effective_engine = bridge.get_effective_engine()
    target_model = bridge.resolve_model_name(model, engine=effective_engine)
    loc = bridge.resolve_location(target_model)
    client = bridge.get_client(location=loc, auth_mode=effective_engine)

    decls, dispatch_map, _ = mcm.build_gemini_function_declarations(mcp_servers, auto_probe_missing=True)
    if len(decls) > 128:
        decls = decls[:128]
        allowed_names = {d.name for d in decls}
        dispatch_map = {k: v for k, v in dispatch_map.items() if k in allowed_names}

    tm_lower = target_model.lower()
    is_gemma = tm_lower.startswith("gemma-")

    def _build_mcp_node_cfg(include_fn_decls: bool = True):
        custom_tools = [types.Tool(function_declarations=decls)] if (include_fn_decls and decls) else None
        if registry:
            return registry.build_generate_content_config(
                model_name=target_model,
                system_instruction=system_instruction,
                thinking_level=thinking_level,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                enable_search=enable_search,
                response_mime_type=response_mime_type,
                tools=custom_tools,
                engine=effective_engine,
                top_p=top_p,
                top_k=top_k,
                seed=seed,
                presence_penalty=presence_penalty,
                frequency_penalty=frequency_penalty,
                stop_sequences=stop_sequences,
                enable_url_context=enable_url_context,
                enable_code_execution=enable_code_execution,
                media_resolution=media_resolution,
                service_tier=service_tier,
                automatic_continuation=automatic_continuation,
                include_thoughts=include_thoughts,
            )
        cfg_fb: Dict[str, Any] = {
            "max_output_tokens": int(max_output_tokens or (8192 if is_gemma else 65536)),
        }
        if system_instruction and not is_gemma:
            cfg_fb["system_instruction"] = system_instruction
        if custom_tools:
            cfg_fb["tools"] = custom_tools
        return types.GenerateContentConfig(**cfg_fb)

    config = _build_mcp_node_cfg(include_fn_decls=True)
    if is_gemma and system_instruction:
        prompt_text = f"{system_instruction}\n\n{prompt_text}"

    contents: List[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=prompt_text)])]

    t0 = time.time()
    all_thoughts: List[str] = []
    final_answers: List[str] = []
    mcp_calls_log: List[Dict[str, Any]] = []
    mcp_result_cache: Dict[str, Dict[str, Any]] = {}
    last_grounding_metadata = None
    tot_p, tot_c, tot_th, tot_ca, tot_cost = 0, 0, 0, 0, 0.0

    for round_idx in range(1, max_tool_rounds + 2):
        swarm_core._check_swarm_abort(session_id)
        is_final_forced_round = bool(round_idx > max_tool_rounds and decls)
        if is_final_forced_round:
            # Keep tools in config so Gemini implicit cache prefix stays intact!
            synth_part = types.Part.from_text(
                text="\n\n[System Note: Tool-call limit reached. Do NOT call any more tools. Synthesize your complete final answer now based on all gathered information.]"
            )
            if contents and getattr(contents[-1], "role", None) == "user" and getattr(contents[-1], "parts", None) is not None:
                contents[-1].parts.append(synth_part)
            else:
                contents.append(types.Content(role="user", parts=[synth_part]))

        usage = None
        parts: List[Any] = []
        model_content = None
        fn_calls: List[Any] = []
        round_texts: List[str] = []

        try:
            stream_parts: List[Any] = []
            response_stream = client.models.generate_content_stream(
                model=target_model,
                contents=contents,
                config=config,
            )
            for chunk in response_stream:
                swarm_core._check_swarm_abort(session_id)
                c_usage = getattr(chunk, "usage_metadata", None)
                if c_usage:
                    usage = c_usage
                c_cand = chunk.candidates[0] if getattr(chunk, "candidates", None) else None
                if c_cand and getattr(c_cand, "grounding_metadata", None):
                    last_grounding_metadata = c_cand.grounding_metadata
                c_content = getattr(c_cand, "content", None) if c_cand else None
                for part in (getattr(c_content, "parts", None) or []):
                    stream_parts.append(part)
                    if getattr(part, "thought", False) and getattr(part, "text", None):
                        all_thoughts.append(part.text)
                        if on_thought_chunk:
                            on_thought_chunk(part.text)
                    elif getattr(part, "function_call", None):
                        fn_calls.append(part.function_call)
                    elif getattr(part, "text", None):
                        round_texts.append(part.text)
            if stream_parts:
                parts = stream_parts
                model_content = types.Content(role="model", parts=stream_parts)
        except Exception as stream_err:
            if "abort" in str(stream_err).lower() or "stopped" in str(stream_err).lower():
                raise
            # Fallback to non-streaming generate_content if streaming fails
            resp = client.models.generate_content(
                model=target_model,
                contents=contents,
                config=config,
            )
            usage = getattr(resp, "usage_metadata", None)
            cand = resp.candidates[0] if getattr(resp, "candidates", None) else None
            if cand and getattr(cand, "grounding_metadata", None):
                last_grounding_metadata = cand.grounding_metadata
            model_content = getattr(cand, "content", None) if cand else None
            parts = list(getattr(model_content, "parts", None) or [])
            fn_calls = []
            round_texts = []
            for part in parts:
                if getattr(part, "thought", False) and getattr(part, "text", None):
                    all_thoughts.append(part.text)
                    if on_thought_chunk:
                        on_thought_chunk(part.text)
                elif getattr(part, "function_call", None):
                    fn_calls.append(part.function_call)
                elif getattr(part, "text", None):
                    round_texts.append(part.text)

        if usage:
            p_tok = getattr(usage, "prompt_token_count", 0) or 0
            c_tok = getattr(usage, "candidates_token_count", 0) or 0
            th_tok = getattr(usage, "thoughts_token_count", 0) or 0
            ca_tok = getattr(usage, "cached_content_token_count", 0) or 0
            t_tok = getattr(usage, "total_token_count", 0) or (p_tok + c_tok + th_tok)
            b_info = tracker.record_usage(
                model=target_model,
                prompt_tokens=p_tok,
                candidate_tokens=c_tok,
                total_tokens=t_tok,
                thoughts_tokens=th_tok,
                cached_tokens=ca_tok,
                engine=effective_engine,
                process_id=session_id,
                step_name=step_name,
                service_tier=service_tier,
            )
            tot_p += p_tok
            tot_c += c_tok
            tot_th += th_tok
            tot_ca += ca_tok
            tot_cost += b_info["call_cost_usd"]

        if not fn_calls or is_final_forced_round:
            final_answers.extend(round_texts)
            break

        # Append model turn verbatim (preserves thought signatures!)
        if model_content is not None:
            contents.append(model_content)

        fn_response_parts = []
        for fc in fn_calls:
            fn_name = getattr(fc, "name", "") or ""
            fn_id = getattr(fc, "id", None)
            fn_args = dict(getattr(fc, "args", None) or {})
            srv_id, orig_tool = dispatch_map.get(fn_name, (mcp_servers[0] if mcp_servers else "", fn_name))
            cache_key = f"{srv_id}::{orig_tool}::{json.dumps(fn_args, sort_keys=True, ensure_ascii=False)}"
            if cache_key in mcp_result_cache:
                call_res = mcp_result_cache[cache_key]
                msg_line = f"\n[MCP CACHE HIT {srv_id}/{orig_tool}] args={json.dumps(fn_args, ensure_ascii=False)[:160]}\n"
                all_thoughts.append(msg_line)
                if on_thought_chunk:
                    on_thought_chunk(msg_line)
            else:
                msg_line = f"\n[MCP {srv_id}/{orig_tool}] args={json.dumps(fn_args, ensure_ascii=False)[:180]}\n"
                all_thoughts.append(msg_line)
                if on_thought_chunk:
                    on_thought_chunk(msg_line)
                call_res = mcm.call_tool(srv_id, orig_tool, fn_args, timeout_sec=25.0)
                if call_res.get("success", False):
                    mcp_result_cache[cache_key] = call_res

            mcp_calls_log.append({
                "round": round_idx,
                "server_id": srv_id,
                "tool": orig_tool,
                "arguments": fn_args,
                "elapsed_ms": 0 if cache_key in mcp_result_cache and "CACHE HIT" in msg_line else call_res.get("elapsed_ms", 0),
                "success": call_res.get("success", False),
                "result_chars": len(call_res.get("text", "")),
                "dedup_hit": "CACHE HIT" in msg_line,
            })
            fr_kwargs: Dict[str, Any] = {
                "name": fn_name,
                "response": {"result": call_res.get("text", "")},
            }
            if fn_id:
                fr_kwargs["id"] = fn_id
            fn_response_parts.append(types.Part(function_response=types.FunctionResponse(**fr_kwargs)))

        contents.append(types.Content(role="user", parts=fn_response_parts))

    final_txt = "".join(t for t in final_answers if t).strip()
    if not final_txt:
        final_txt = "Completed MCP tool execution (no additional text returned)."

    if last_grounding_metadata:
        queries = getattr(last_grounding_metadata, "web_search_queries", None) or []
        chunks = getattr(last_grounding_metadata, "grounding_chunks", None) or []
        sources = []
        for c in chunks:
            if hasattr(c, "web") and c.web:
                title = getattr(c.web, "title", "Source") or "Source"
                uri = getattr(c.web, "uri", "") or ""
                if uri:
                    sources.append(f"- [{title}]({uri})")
        if sources or queries:
            q_md = ", ".join(f"`{q}`" for q in queries) if queries else ""
            sources_md = "\n".join(dict.fromkeys(sources))
            grounding_sec = "\n\n---\n**🌐 Google Search Grounding Sources:**\n"
            if q_md:
                grounding_sec += f"- **Queries:** {q_md}\n"
            if sources_md:
                grounding_sec += f"- **Sources:**\n{sources_md}\n"
            final_txt += grounding_sec

    return {
        "model": target_model,
        "text": final_txt,
        "thought_text": "".join(all_thoughts).strip(),
        "elapsed_sec": round(time.time() - t0, 2),
        "prompt_tokens": tot_p,
        "candidate_tokens": tot_c,
        "thoughts_tokens": tot_th,
        "cached_tokens": tot_ca,
        "total_tokens": tot_p + tot_c + tot_th,
        "call_cost_usd": round(tot_cost, 6),
        "mcp_calls": mcp_calls_log,
    }


def orchestrate_custom_swarm(workflow_payload: Dict[str, Any], session_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Executes a user-defined multi-stage, sequential/parallel, MCP-enabled Custom Swarm pipeline.
    Persists live progress to SwarmSessions/<session_id>.json so Swarm Studio, Node Inspector,
    and the 512 KB Cache Log display real-time telemetry.
    """
    wf = _normalize_workflow(workflow_payload)
    if not wf["stages"]:
        raise ValueError("Custom Swarm requires at least one stage with one agent node.")
    if not wf["user_goal"]:
        raise ValueError("User goal / prompt is required.")

    sid = session_id or f"custom_swarm_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    effective_engine = bridge.get_effective_engine()

    # Load grounding files once for static prefix consistency
    grounding_str = swarm_core.load_grounding_files(wf["context_files"], extra_text=wf["user_goal"])
    grounding_files_info = []
    for fp in wf["context_files"]:
        clean_fp = os.path.normpath(fp)
        sz = os.path.getsize(clean_fp) if os.path.exists(clean_fp) else 0
        grounding_files_info.append({
            "path": clean_fp,
            "name": os.path.basename(clean_fp),
            "size_bytes": sz,
            "size_kb": round(sz / 1024, 1),
            "exists": os.path.exists(clean_fp),
        })

    # Static prefix first -> maximizes implicit caching for same-model stages!
    static_sections = []
    if grounding_str:
        static_sections.append(f"<grounding_files>\n{grounding_str}\n</grounding_files>")
    chat_hist = str(workflow_payload.get("chat_history") or "").strip()
    if chat_hist:
        static_sections.append(f"<chat_history>\n{chat_hist}\n</chat_history>")
    static_sections.append(f"<user_goal>\n{wf['user_goal']}\n</user_goal>")
    static_prefix = "\n\n".join(static_sections)

    # Flatten nodes for Swarm Studio visualization
    flat_nodes: List[Dict[str, Any]] = []
    node_lookup: Dict[str, Dict[str, Any]] = {}
    for s_idx, st in enumerate(wf["stages"]):
        for nd in st["nodes"]:
            n_obj = {
                "id": nd["id"],
                "name": f"{nd['name']} (S{s_idx + 1})",
                "model": nd["model"],
                "stage_index": s_idx + 1,
                "stage_name": st["name"],
                "execution": st["execution"],
                "mcp_servers": nd["mcp_servers"],
                "status": "WAITING",
                "thinking_level": nd["thinking_level"],
                "elapsed_sec": 0,
                "tokens": 0,
                "cached_tokens": 0,
                "thoughts_tokens": 0,
                "cost_usd": 0.0,
                "mcp_calls": 0,
                "output": "",
                "live_thought": "",
            }
            flat_nodes.append(n_obj)
            node_lookup[nd["id"]] = n_obj

    run_context = {
        "mode": "custom_builder",
        "domain": "custom",
        "engine": effective_engine,
        "dynamic_search": any(nd["enable_search"] for st in wf["stages"] for nd in st["nodes"]),
        "auto_inject": False,
        "grounding_files": grounding_files_info,
        "grounding_chars": len(grounding_str or ""),
        "chat_turns_count": 0,
        "chat_turns_preview": [],
        "knowledge_topics": [],
        "saved_links": [],
        "detected_skills": [],
    }

    start_ts = time.time()
    thoughts_log: List[Dict[str, Any]] = []
    telemetry: List[str] = [
        f"Custom Swarm started | Engine={effective_engine.upper()} | Stages={len(wf['stages'])} | Nodes={len(flat_nodes)}"
    ]

    current_state: Dict[str, Any] = {
        "session_id": sid,
        "mode": "custom_builder",
        "active": True,
        "paused": False,
        "status": "RUNNING",
        "goal": f"[{wf['title']}] {wf['user_goal']}",
        "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "current_phase": 1,
        "current_phase_name": f"Stage 1/{len(wf['stages'])}: {wf['stages'][0]['name']}",
        "elapsed_sec": 0,
        "total_tokens": 0,
        "total_prompt_tokens": 0,
        "total_candidate_tokens": 0,
        "total_cached_tokens": 0,
        "total_thoughts_tokens": 0,
        "total_cost_usd": 0.0,
        "nodes": flat_nodes,
        "thoughts_log": thoughts_log,
        "telemetry": telemetry,
        "grounding_files": grounding_files_info,
        "run_context": run_context,
        "workflow": wf,
        "final_blueprint": "",
    }
    ctrl = swarm_core._get_or_create_control(sid)
    with swarm_core._SWARM_CONTROLS_LOCK:
        ctrl["state_ref"] = current_state
    swarm_core.save_live_state(current_state)

    state_lock = threading.Lock()
    stage_outputs_history: List[List[Dict[str, str]]] = []
    # Track last interaction_id per (model, system_instruction_hash) for sequential Interactions API KV-cache chaining
    import hashlib as _hl
    sys_hash_val = _hl.sha256((wf.get("system_instruction") or "").encode("utf-8")).hexdigest()[:16]
    last_ix_by_model: Dict[Tuple[str, str], str] = {}

    def _run_single_node(s_idx: int, stage: Dict[str, Any], node_cfg: Dict[str, Any], prev_stage_outs: List[Dict[str, str]], all_prev_outs: List[Dict[str, str]], allow_ix_chain: bool = False) -> Dict[str, str]:
        swarm_core._check_swarm_abort(sid, current_state)
        n_obj = node_lookup[node_cfg["id"]]
        with state_lock:
            n_obj["status"] = "RUNNING"
            n_obj["started_at"] = time.time()
            current_state["elapsed_sec"] = round(time.time() - start_ts, 1)
            swarm_core.save_live_state(current_state)

        upstream_list = []
        if node_cfg["input_mode"] == "all_previous":
            upstream_list = all_prev_outs
        elif node_cfg["input_mode"] == "previous_stage":
            upstream_list = prev_stage_outs

        upstream_block = ""
        if upstream_list:
            chunks = [f"### Output from {u['node_name']} ({u['model']})\n{u['text']}" for u in upstream_list]
            upstream_block = "<upstream_outputs>\n" + "\n\n".join(chunks) + "\n</upstream_outputs>"

        steer_blk = swarm_core._get_steer_context_block(sid)
        skill_blk = ""
        if node_cfg.get("skill_prompt"):
            sk_lbl = node_cfg.get("skill_name") or node_cfg.get("skill_id") or "custom"
            skill_blk = f"<agent_skill name=\"{sk_lbl}\">\n{node_cfg['skill_prompt']}\n</agent_skill>"
        directive_block = (
            f"<stage_directive stage=\"{stage['name']}\" role=\"{node_cfg['name']}\">\n"
            f"{node_cfg['goal']}\n"
            f"</stage_directive>"
        )
        trailing_parts = [p for p in (upstream_block, steer_blk, skill_blk, directive_block) if p]
        incremental_prompt = "\n\n".join(trailing_parts)
        full_prompt = static_prefix + "\n\n" + incremental_prompt

        swarm_core._attach_node_context(
            node=n_obj,
            role=node_cfg["name"],
            model=node_cfg["model"],
            thinking_level=node_cfg["thinking_level"],
            enable_search=node_cfg["enable_search"],
            prompt_str=full_prompt,
            system_str=wf["system_instruction"],
            upstream_agents=[u["node_name"] for u in upstream_list],
            directive_text=node_cfg["instruction"],
            run_context=run_context,
        )
        if isinstance(n_obj.get("context_info"), dict):
            n_obj["context_info"].update({
                "max_output_tokens": node_cfg.get("max_output_tokens"),
                "temperature": node_cfg.get("temperature"),
                "enable_url_context": node_cfg.get("enable_url_context", False),
                "enable_code_execution": node_cfg.get("enable_code_execution", False),
                "media_resolution": node_cfg.get("media_resolution"),
                "service_tier": node_cfg.get("service_tier"),
                "response_mime_type": node_cfg.get("response_mime_type"),
                "automatic_continuation": node_cfg.get("automatic_continuation"),
            })

        last_save_ts = [0.0]

        def _on_thought(chunk: str):
            with state_lock:
                n_obj["live_thought"] = (n_obj.get("live_thought", "") + chunk)[-8000:]
                now = time.time()
                if now - last_save_ts[0] >= 1.0:
                    last_save_ts[0] = now
                    current_state["elapsed_sec"] = round(now - start_ts, 1)
                    swarm_core.save_live_state(current_state)

        try:
            ix_key = (str(node_cfg["model"]), sys_hash_val)
            prev_ix_id = last_ix_by_model.get(ix_key) if allow_ix_chain else None
            has_advanced_gc_only = bool(
                node_cfg.get("enable_url_context")
                or node_cfg.get("enable_code_execution")
                or node_cfg.get("response_mime_type")
                or node_cfg.get("service_tier")
                or node_cfg.get("media_resolution")
                or node_cfg.get("seed") is not None
                or node_cfg.get("top_p") is not None
                or node_cfg.get("top_k") is not None
            )
            can_use_ix = (
                not node_cfg["mcp_servers"]
                and not has_advanced_gc_only
                and ("gemini-4" in str(node_cfg["model"]).lower() or "gemini-3" in str(node_cfg["model"]).lower())
            )

            if node_cfg["mcp_servers"]:
                res = _call_node_with_mcp_tools(
                    model=node_cfg["model"],
                    prompt_text=full_prompt,
                    system_instruction=wf["system_instruction"],
                    thinking_level=node_cfg["thinking_level"],
                    temperature=node_cfg["temperature"],
                    mcp_servers=node_cfg["mcp_servers"],
                    session_id=sid,
                    step_name=n_obj["name"],
                    on_thought_chunk=_on_thought,
                    enable_search=node_cfg["enable_search"],
                    enable_url_context=node_cfg.get("enable_url_context", False),
                    enable_code_execution=node_cfg.get("enable_code_execution", False),
                    max_output_tokens=node_cfg.get("max_output_tokens"),
                    top_p=node_cfg.get("top_p"),
                    top_k=node_cfg.get("top_k"),
                    seed=node_cfg.get("seed"),
                    presence_penalty=node_cfg.get("presence_penalty"),
                    frequency_penalty=node_cfg.get("frequency_penalty"),
                    stop_sequences=node_cfg.get("stop_sequences"),
                    media_resolution=node_cfg.get("media_resolution"),
                    response_mime_type=node_cfg.get("response_mime_type"),
                    service_tier=node_cfg.get("service_tier"),
                    automatic_continuation=node_cfg.get("automatic_continuation"),
                    include_thoughts=node_cfg.get("include_thoughts", True),
                )
            elif can_use_ix and allow_ix_chain:
                try:
                    ix_input = incremental_prompt if prev_ix_id else full_prompt
                    res = swarm_core.call_interactions_with_thinking(
                        model=node_cfg["model"],
                        input_text=ix_input,
                        location="global",
                        system_instruction=wf["system_instruction"],
                        previous_interaction_id=prev_ix_id,
                        thinking_level=node_cfg["thinking_level"],
                        temperature=node_cfg["temperature"],
                        max_output_tokens=node_cfg.get("max_output_tokens") or 1048576,
                        enable_search=node_cfg["enable_search"],
                        on_thought_chunk=_on_thought,
                    )
                    if res.get("interaction_id"):
                        with state_lock:
                            last_ix_by_model[ix_key] = res["interaction_id"]
                except Exception as ix_exc:
                    swarm_core.log_swarm(f"[CustomSwarm] Interactions fallback to generate_content for {node_cfg['name']}: {ix_exc}")
                    res = swarm_core.call_model_with_thinking(
                        model=node_cfg["model"],
                        prompt=full_prompt,
                        system_instruction=wf["system_instruction"],
                        thinking_level=node_cfg["thinking_level"],
                        temperature=node_cfg["temperature"],
                        enable_search=node_cfg["enable_search"],
                        conversation_id=sid,
                        step_name=n_obj["name"],
                        on_thought_chunk=_on_thought,
                        max_output_tokens=node_cfg.get("max_output_tokens"),
                        response_mime_type=node_cfg.get("response_mime_type"),
                        top_p=node_cfg.get("top_p"),
                        top_k=node_cfg.get("top_k"),
                        seed=node_cfg.get("seed"),
                        presence_penalty=node_cfg.get("presence_penalty"),
                        frequency_penalty=node_cfg.get("frequency_penalty"),
                        stop_sequences=node_cfg.get("stop_sequences"),
                        enable_url_context=node_cfg.get("enable_url_context", False),
                        enable_code_execution=node_cfg.get("enable_code_execution", False),
                        media_resolution=node_cfg.get("media_resolution"),
                        service_tier=node_cfg.get("service_tier"),
                        automatic_continuation=node_cfg.get("automatic_continuation"),
                        include_thoughts=node_cfg.get("include_thoughts", True),
                    )
            else:
                res = swarm_core.call_model_with_thinking(
                    model=node_cfg["model"],
                    prompt=full_prompt,
                    system_instruction=wf["system_instruction"],
                    thinking_level=node_cfg["thinking_level"],
                    temperature=node_cfg["temperature"],
                    enable_search=node_cfg["enable_search"],
                    conversation_id=sid,
                    step_name=n_obj["name"],
                    on_thought_chunk=_on_thought,
                    max_output_tokens=node_cfg.get("max_output_tokens"),
                    response_mime_type=node_cfg.get("response_mime_type"),
                    top_p=node_cfg.get("top_p"),
                    top_k=node_cfg.get("top_k"),
                    seed=node_cfg.get("seed"),
                    presence_penalty=node_cfg.get("presence_penalty"),
                    frequency_penalty=node_cfg.get("frequency_penalty"),
                    stop_sequences=node_cfg.get("stop_sequences"),
                    enable_url_context=node_cfg.get("enable_url_context", False),
                    enable_code_execution=node_cfg.get("enable_code_execution", False),
                    media_resolution=node_cfg.get("media_resolution"),
                    service_tier=node_cfg.get("service_tier"),
                    automatic_continuation=node_cfg.get("automatic_continuation"),
                    include_thoughts=node_cfg.get("include_thoughts", True),
                )

            with state_lock:
                n_obj["status"] = "COMPLETED"
                n_obj["model"] = res.get("model", node_cfg["model"])
                n_obj["output"] = res.get("text", "")
                n_obj["thought_text"] = res.get("thought_text", "")
                n_obj["elapsed_sec"] = res.get("elapsed_sec", 0)
                n_obj["tokens"] = res.get("total_tokens", 0)
                n_obj["cached_tokens"] = res.get("cached_tokens", 0)
                n_obj["thoughts_tokens"] = res.get("thoughts_tokens", 0)
                n_obj["cost_usd"] = res.get("call_cost_usd", 0.0)
                n_obj["mcp_calls"] = len(res.get("mcp_calls") or [])
                n_obj["mcp_calls_log"] = res.get("mcp_calls") or []

                p_t = res.get("prompt_tokens", 0)
                c_t = res.get("candidate_tokens", 0)
                ca_t = res.get("cached_tokens", 0)
                th_t = res.get("thoughts_tokens", 0)
                tot_t = res.get("total_tokens", 0)
                cost_v = res.get("call_cost_usd", 0.0)

                current_state["total_prompt_tokens"] += p_t
                current_state["total_candidate_tokens"] += c_t
                current_state["total_cached_tokens"] += ca_t
                current_state["total_thoughts_tokens"] += th_t
                current_state["total_tokens"] += tot_t
                current_state["total_cost_usd"] = round(current_state["total_cost_usd"] + cost_v, 6)
                current_state["elapsed_sec"] = round(time.time() - start_ts, 1)

                if res.get("thought_text"):
                    thoughts_log.append({
                        "agent": n_obj["name"],
                        "model": n_obj["model"],
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                        "text": res["thought_text"][:4000],
                    })
                hit_pct = round((ca_t / p_t) * 100.0, 1) if p_t > 0 else 0.0
                mcp_note = f" | MCP calls: {n_obj['mcp_calls']}" if n_obj["mcp_calls"] else ""
                telemetry.append(
                    f"[{n_obj['name']}] {n_obj['model']} | {n_obj['elapsed_sec']}s | "
                    f"prompt={p_t:,} (cached={ca_t:,} [{hit_pct}%]) | out={c_t + th_t:,} | ${cost_v:.6f}{mcp_note}"
                )
                swarm_core.save_live_state(current_state)

            return {"node_name": n_obj["name"], "model": n_obj["model"], "text": res.get("text", "")}
        except Exception as exc:
            with state_lock:
                n_obj["status"] = "FAILED"
                n_obj["error"] = str(exc)
                telemetry.append(f"[{n_obj['name']}] FAILED: {exc}")
                swarm_core.save_live_state(current_state)
            raise

    try:
        all_prev_outs: List[Dict[str, str]] = []
        prev_stage_outs: List[Dict[str, str]] = []

        for s_idx, stage in enumerate(wf["stages"]):
            swarm_core._check_swarm_abort(sid, current_state)
            with state_lock:
                current_state["current_phase"] = s_idx + 1
                current_state["current_phase_name"] = f"Stage {s_idx + 1}/{len(wf['stages'])}: {stage['name']} ({stage['execution']})"
                swarm_core.save_live_state(current_state)

            stage_results: List[Dict[str, str]] = []
            if stage["execution"] == "parallel" and len(stage["nodes"]) > 1:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(stage["nodes"]))) as pool:
                    futs = [
                        pool.submit(_run_single_node, s_idx, stage, nd, prev_stage_outs, all_prev_outs)
                        for nd in stage["nodes"]
                    ]
                    for fut in futs:
                        stage_results.append(fut.result())
            else:
                for nd in stage["nodes"]:
                    res_node = _run_single_node(s_idx, stage, nd, prev_stage_outs, all_prev_outs, allow_ix_chain=True)
                    stage_results.append(res_node)

            stage_outputs_history.append(stage_results)
            prev_stage_outs = stage_results
            all_prev_outs.extend(stage_results)

            # Optional circuit breaker check
            cb = wf["circuit_breaker_usd"]
            if cb > 0 and current_state["total_cost_usd"] >= cb and s_idx < len(wf["stages"]) - 1:
                res_cb = swarm_core.pause_swarm_indefinitely(
                    sid,
                    current_state,
                    reason=f"Circuit breaker reached (${current_state['total_cost_usd']:.4f} >= ${cb:.2f})",
                    questions=["Continue to next stage?"],
                )
                if res_cb.get("abort"):
                    raise RuntimeError("Aborted at circuit breaker checkpoint.")
            elif wf["enable_checkpoints"] and s_idx < len(wf["stages"]) - 1:
                res_cp = swarm_core.pause_swarm_indefinitely(
                    sid,
                    current_state,
                    reason=f"Stage {s_idx + 1} complete — awaiting approval for Stage {s_idx + 2}",
                    questions=[f"Approve proceeding to {wf['stages'][s_idx + 1]['name']}?"],
                )
                if res_cp.get("abort"):
                    raise RuntimeError("Aborted at stage checkpoint.")

        # Build final blueprint from the final stage output(s)
        final_stage_res = stage_outputs_history[-1] if stage_outputs_history else []
        if len(final_stage_res) == 1:
            final_bp = final_stage_res[0]["text"]
        else:
            final_bp = "\n\n---\n\n".join(
                f"## {item['node_name']} ({item['model']})\n\n{item['text']}"
                for item in final_stage_res
            )

        p_tot = current_state["total_prompt_tokens"]
        ca_tot = current_state["total_cached_tokens"]
        cache_pct = round((ca_tot / p_tot) * 100.0, 1) if p_tot > 0 else 0.0
        summary_footer = (
            f"\n\n---\n"
            f"**Custom Swarm Summary ({wf['title']}):**\n"
            f"- **Engine:** {effective_engine.upper()}\n"
            f"- **Tokens:** {current_state['total_tokens']:,} "
            f"(Prompt: {p_tot:,} | Cached: {ca_tot:,} [{cache_pct}%] | Thoughts: {current_state['total_thoughts_tokens']:,})\n"
            f"- **Total Billed Cost:** ${current_state['total_cost_usd']:.6f} USD"
        )
        current_state["final_blueprint"] = final_bp + summary_footer
        current_state["active"] = False
        current_state["status"] = "COMPLETED"
        current_state["current_phase_name"] = "Custom Swarm Completed"
        current_state["elapsed_sec"] = round(time.time() - start_ts, 1)
        telemetry.append(
            f"Completed in {current_state['elapsed_sec']}s | Cache hit: {ca_tot:,}/{p_tot:,} ({cache_pct}%) | Total Cost: ${current_state['total_cost_usd']:.6f}"
        )
        swarm_core.save_live_state(current_state)
        return current_state

    except Exception as exc:
        current_state["active"] = False
        current_state["status"] = "FAILED"
        current_state["last_error"] = str(exc)
        current_state["current_phase_name"] = f"Custom Swarm Failed: {str(exc)[:100]}"
        current_state["elapsed_sec"] = round(time.time() - start_ts, 1)
        swarm_core.save_live_state(current_state)
        return current_state
