# -*- coding: utf-8 -*-
"""
VertexModelRegistry.py - Központi Vertex AI Modell-Képesség Mátrix és Konfigurációs Motor.
Egyetlen forrásként definiálja a modellek képességeit, helyeit, thinking architektúráját,
árazását és a Google GenAI SDK típusos konfigurációit.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Set


@dataclass(frozen=True)
class ModelPricing:
    prompt: Decimal
    candidate: Decimal
    cached: Decimal


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    family: str  # "gemini-4", "gemini-3", "gemini-2.5", "gemma-4", "embedding"
    location: str  # "global" or "us-central1"
    thinking_type: Optional[str]  # "level", "budget", None
    max_output_tokens: int
    supports_search_grounding: bool
    supports_context_cache: bool
    supports_structured_output: bool
    temperature_behavior: str  # "ignored", "allowed", "requires_search_override"
    pricing: ModelPricing
    description: str
    aliases: Tuple[str, ...] = field(default_factory=tuple)
    # Deep SDK 3.6.1 capability & best-practice metadata
    supported_thinking_levels: Tuple[str, ...] = ("LOW", "MEDIUM", "HIGH")
    default_thinking_level: str = "HIGH"
    default_output_tokens: int = 65536
    supports_long_decode: bool = False
    sampling_policy: str = "deprecated_omit"  # "deprecated_omit", "default_recommended", "configurable"
    default_temperature: Optional[float] = None
    supports_url_context: bool = False
    supports_code_execution: bool = False
    supports_media_resolution: bool = True
    supports_service_tier: bool = False
    supports_explicit_cache: bool = False
    supports_implicit_cache: bool = True
    implicit_cache_min_tokens: int = 4096
    cache_discount_pct: int = 90
    deprecated: bool = False


# Official Google Cloud Vertex AI & Gemini Developer API Specs (SDK google-genai 3.6.1)
_REGISTRY_SPECS: Dict[str, ModelSpec] = {
    "gemini-4-neon": ModelSpec(
        model_id="gemini-4-neon",
        family="gemini-4",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("3.00"), candidate=Decimal("15.00"), cached=Decimal("0.15")),
        description="Frontier Multimodal Deep Reasoning & Implementation (Gemini 4 Neon)",
        aliases=("neon", "gemini-4-neon-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH", "XHIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "gemini-4-carbon": ModelSpec(
        model_id="gemini-4-carbon",
        family="gemini-4",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("4.00"), candidate=Decimal("20.00"), cached=Decimal("0.20")),
        description="Frontier Reasoning & Architecture Director (Gemini 4 Carbon)",
        aliases=("carbon", "gemini-4-carbon-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "gemini-4-argon": ModelSpec(
        model_id="gemini-4-argon",
        family="gemini-4",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("4.00"), candidate=Decimal("20.00"), cached=Decimal("0.20")),
        description="Enterprise Engineering & Compliance Auditor (Gemini 4 Argon)",
        aliases=("argon", "gemini-4-argon-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "gemini-4-hydrogen": ModelSpec(
        model_id="gemini-4-hydrogen",
        family="gemini-4",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("1.50"), candidate=Decimal("7.50"), cached=Decimal("0.075")),
        description="Agile Speed Worker & Power Fx Code Generator (Gemini 4 Hydrogen)",
        aliases=("hydrogen", "gemini-4-hydrogen-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH", "XHIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "gemini-3.8-flash": ModelSpec(
        model_id="gemini-3.8-flash",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.75"), candidate=Decimal("3.75"), cached=Decimal("0.075")),
        description="High-Efficiency Multimodal Reasoning (Gemini 3.8 Flash)",
        aliases=("3.8-flash", "gemini-3.8-flash-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-3.7-flash": ModelSpec(
        model_id="gemini-3.7-flash",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.75"), candidate=Decimal("3.75"), cached=Decimal("0.075")),
        description="Advanced Reasoning & Multimodal Flash (Gemini 3.7 Flash)",
        aliases=("3.7-flash", "gemini-3.7-flash-preview"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-3.6-flash": ModelSpec(
        model_id="gemini-3.6-flash",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.75"), candidate=Decimal("3.75"), cached=Decimal("0.075")),
        description="Stable Generation Flash (Gemini 3.6 Flash)",
        aliases=("3.6-flash",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-3.5-flash": ModelSpec(
        model_id="gemini-3.5-flash",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="allowed",
        pricing=ModelPricing(prompt=Decimal("0.75"), candidate=Decimal("3.75"), cached=Decimal("0.075")),
        description="Previous Generation Flash (Gemini 3.5 Flash)",
        aliases=("3.5-flash",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MEDIUM",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="default_recommended",
        default_temperature=1.0,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-3.5-flash-lite": ModelSpec(
        model_id="gemini-3.5-flash-lite",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.30"), candidate=Decimal("2.50"), cached=Decimal("0.03")),
        description="Fast Low-Cost Flash Lite (Gemini 3.5 Flash Lite)",
        aliases=("3.5-flash-lite",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MINIMAL",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-3.1-flash-lite": ModelSpec(
        model_id="gemini-3.1-flash-lite",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="allowed",
        pricing=ModelPricing(prompt=Decimal("0.25"), candidate=Decimal("1.50"), cached=Decimal("0.025")),
        description="Ultra-Fast Flash Lite (Gemini 3.1 Flash Lite)",
        aliases=("3.1-flash-lite",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="MINIMAL",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="default_recommended",
        default_temperature=1.0,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemma-4-26b-a4b-it": ModelSpec(
        model_id="gemma-4-26b-a4b-it",
        family="gemma-4",
        location="global",
        thinking_type=None,
        max_output_tokens=8192,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=True,
        temperature_behavior="allowed",
        pricing=ModelPricing(prompt=Decimal("0.20"), candidate=Decimal("0.60"), cached=Decimal("0.20")),
        description="Open Weights Gemma 4 26B A4B Instruct",
        aliases=("gemma-4-26b",),
        supported_thinking_levels=(),
        default_thinking_level="NONE",
        default_output_tokens=8192,
        supports_long_decode=False,
        sampling_policy="configurable",
        default_temperature=0.2,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=False,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
    ),
    "gemini-3.1-pro-preview": ModelSpec(
        model_id="gemini-3.1-pro-preview",
        family="gemini-3",
        location="global",
        thinking_type="level",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="allowed",
        pricing=ModelPricing(prompt=Decimal("2.00"), candidate=Decimal("12.00"), cached=Decimal("0.20")),
        description="High-Capacity Enterprise Pro (Gemini 3.1 Pro Preview)",
        aliases=("3.1-pro", "gemini-3.1-pro"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="default_recommended",
        default_temperature=1.0,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=True,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=90,
    ),
    "gemini-2.5-pro": ModelSpec(
        model_id="gemini-2.5-pro",
        family="gemini-2.5",
        location="global",
        thinking_type="budget",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="requires_search_override",
        pricing=ModelPricing(prompt=Decimal("1.25"), candidate=Decimal("10.00"), cached=Decimal("0.125")),
        description="Legacy Enterprise Reasoning (Gemini 2.5 Pro - Deprecated)",
        aliases=("2.5-pro",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="configurable",
        default_temperature=0.2,
        supports_url_context=False,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=2048,
        cache_discount_pct=90,
        deprecated=True,
    ),
    "gemini-2.5-flash": ModelSpec(
        model_id="gemini-2.5-flash",
        family="gemini-2.5",
        location="global",
        thinking_type="budget",
        max_output_tokens=65536,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=True,
        temperature_behavior="requires_search_override",
        pricing=ModelPricing(prompt=Decimal("0.30"), candidate=Decimal("2.50"), cached=Decimal("0.03")),
        description="Legacy Workhorse (Gemini 2.5 Flash - Deprecated)",
        aliases=("2.5-flash",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="configurable",
        default_temperature=0.2,
        supports_url_context=False,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=True,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=2048,
        cache_discount_pct=90,
        deprecated=True,
    ),
    "gemini-2.5-flash-image": ModelSpec(
        model_id="gemini-2.5-flash-image",
        family="gemini-2.5",
        location="us-central1",
        thinking_type="budget",
        max_output_tokens=65536,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=False,
        temperature_behavior="allowed",
        pricing=ModelPricing(prompt=Decimal("0.30"), candidate=Decimal("2.50"), cached=Decimal("0.03")),
        description="Legacy Vision Flash (Gemini 2.5 Flash Image - Deprecated)",
        aliases=("flash-image",),
        supported_thinking_levels=("MINIMAL", "LOW", "MEDIUM", "HIGH"),
        default_thinking_level="LOW",
        default_output_tokens=65536,
        supports_long_decode=False,
        sampling_policy="configurable",
        default_temperature=0.7,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
        deprecated=True,
    ),
    "gemini-decision-1": ModelSpec(
        model_id="gemini-decision-1",
        family="decision",
        location="global",
        thinking_type=None,
        max_output_tokens=0,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.10"), candidate=Decimal("0.00"), cached=Decimal("0.00")),
        description="Calibrated Multimodal Decisions API (Noul / Choice / Score, 0 output tokens)",
        aliases=("decision-1",),
        supported_thinking_levels=(),
        default_thinking_level="NONE",
        default_output_tokens=0,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
    ),
    "gemini-embedding-2": ModelSpec(
        model_id="gemini-embedding-2",
        family="embedding",
        location="global",
        thinking_type=None,
        max_output_tokens=0,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.20"), candidate=Decimal("0.20"), cached=Decimal("0.04")),
        description="Multimodal Semantic Embedding 2 (Text, Image, Audio, Video, PDF)",
        aliases=("embed-2", "gemini-embedding-2-preview"),
        supported_thinking_levels=(),
        default_thinking_level="NONE",
        default_output_tokens=0,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=False,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
    ),
    "antigravity-preview-09-2026": ModelSpec(
        model_id="antigravity-preview-09-2026",
        family="managed-agent",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("4.00"), candidate=Decimal("20.00"), cached=Decimal("0.20")),
        description="Managed Antigravity Coding & Tool Orchestration Agent",
        aliases=("antigravity-agent", "antigravity-preview-05-2026"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "deep-research-preview-04-2026": ModelSpec(
        model_id="deep-research-preview-04-2026",
        family="managed-agent",
        location="global",
        thinking_type="level",
        max_output_tokens=1048576,
        supports_search_grounding=True,
        supports_context_cache=True,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("4.00"), candidate=Decimal("20.00"), cached=Decimal("0.20")),
        description="Managed Autonomous Deep Research Agent",
        aliases=("deep-research", "deep-research-max-preview-04-2026"),
        supported_thinking_levels=("LOW", "MEDIUM", "HIGH"),
        default_thinking_level="HIGH",
        default_output_tokens=65536,
        supports_long_decode=True,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=True,
        supports_code_execution=True,
        supports_media_resolution=True,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=True,
        implicit_cache_min_tokens=4096,
        cache_discount_pct=95,
    ),
    "text-embedding-004": ModelSpec(
        model_id="text-embedding-004",
        family="embedding",
        location="us-central1",
        thinking_type=None,
        max_output_tokens=0,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.025"), candidate=Decimal("0.025"), cached=Decimal("0.005")),
        description="Legacy Text Embedding (text-embedding-004 - Deprecated)",
        aliases=("embed-004",),
        supported_thinking_levels=(),
        default_thinking_level="NONE",
        default_output_tokens=0,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=False,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
        deprecated=True,
    ),
    "gemini-embedding-001": ModelSpec(
        model_id="gemini-embedding-001",
        family="embedding",
        location="us-central1",
        thinking_type=None,
        max_output_tokens=0,
        supports_search_grounding=False,
        supports_context_cache=False,
        supports_structured_output=False,
        temperature_behavior="ignored",
        pricing=ModelPricing(prompt=Decimal("0.15"), candidate=Decimal("0.15"), cached=Decimal("0.03")),
        description="Multilingual Text Embedding (gemini-embedding-001)",
        aliases=("embed-001",),
        supported_thinking_levels=(),
        default_thinking_level="NONE",
        default_output_tokens=0,
        supports_long_decode=False,
        sampling_policy="deprecated_omit",
        default_temperature=None,
        supports_url_context=False,
        supports_code_execution=False,
        supports_media_resolution=False,
        supports_service_tier=False,
        supports_explicit_cache=False,
        supports_implicit_cache=False,
        implicit_cache_min_tokens=0,
        cache_discount_pct=0,
    ),
}

# Alias index for O(1) lookup
_ALIAS_MAP: Dict[str, str] = {}
for mid, spec in _REGISTRY_SPECS.items():
    _ALIAS_MAP[mid.lower()] = mid
    for a in spec.aliases:
        _ALIAS_MAP[a.lower()] = mid

DEFAULT_SPEC = _REGISTRY_SPECS["gemini-4-carbon"]


def get_model_spec(model_name: Optional[str]) -> ModelSpec:
    """Returns the ModelSpec for any canonical name, alias, or substring."""
    if not model_name:
        return DEFAULT_SPEC
    raw = model_name.strip().lower()
    if raw in _ALIAS_MAP:
        return _REGISTRY_SPECS[_ALIAS_MAP[raw]]
    
    # Substring / pattern matching
    for mid, spec in _REGISTRY_SPECS.items():
        if mid in raw:
            return spec
        for a in spec.aliases:
            if a in raw:
                return spec

    # Fallback to family match or default
    if any(k in raw for k in ("gemini-4", "neon", "carbon", "argon", "hydrogen")):
        return DEFAULT_SPEC
    if "2.5" in raw and "pro" in raw:
        return _REGISTRY_SPECS["gemini-2.5-pro"]
    if "2.5" in raw:
        return _REGISTRY_SPECS["gemini-2.5-flash"]
    if "3.8" in raw or "flash" in raw:
        return _REGISTRY_SPECS["gemini-3.8-flash"]
    if "embedding" in raw or "embed" in raw:
        return _REGISTRY_SPECS["gemini-embedding-2"]
    if "decision" in raw:
        return _REGISTRY_SPECS["gemini-decision-1"]

    return DEFAULT_SPEC


def resolve_location(model_name: str, requested_location: Optional[str] = None) -> str:
    """Returns the correct GCP Vertex AI region for the specified model."""
    if requested_location:
        return requested_location
    spec = get_model_spec(model_name)
    return spec.location


def is_gemini_4(model_name: str) -> bool:
    """Returns True if the model belongs to the Gemini 4 family."""
    return get_model_spec(model_name).family == "gemini-4"


def get_pricing_rates(model_name: str, prompt_tokens: int = 0) -> Dict[str, Decimal]:
    """Returns prompt, candidate, and cached rates for 1M tokens."""
    spec = get_model_spec(model_name)
    m_clean = spec.model_id
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    rates = {
        "prompt": spec.pricing.prompt,
        "candidate": spec.pricing.candidate,
        "cached": spec.pricing.cached
    }

    if m_clean in ("gemini-4-carbon", "gemini-4-argon") and today_str >= "2026-12-01":
        return {"prompt": Decimal("4.00"), "candidate": Decimal("20.00"), "cached": Decimal("0.20")}
    if m_clean in ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash") and today_str >= "2027-01-01":
        return {"prompt": Decimal("1.50"), "candidate": Decimal("7.50"), "cached": Decimal("0.15")}
    if m_clean == "gemini-3.1-pro-preview" and prompt_tokens > 200000:
        return {"prompt": Decimal("4.00"), "candidate": Decimal("18.00"), "cached": Decimal("0.40")}
    if m_clean == "gemini-2.5-pro" and prompt_tokens > 200000:
        return {"prompt": Decimal("2.50"), "candidate": Decimal("15.00"), "cached": Decimal("0.25")}
    return rates


def clamp_thinking_level(
    model_name: str,
    thinking_level: Optional[str] = None,
    has_tools: bool = False,
) -> str:
    """Clamps thinking_level to a model's official supported values and vendor defaults."""
    spec = get_model_spec(model_name)
    if not spec.thinking_type or not spec.supported_thinking_levels:
        return "NONE"

    raw = str(thinking_level or "").strip().upper()
    if not raw:
        eff = spec.default_thinking_level
    else:
        eff = raw

    if eff not in spec.supported_thinking_levels:
        if eff == "XHIGH" and "HIGH" in spec.supported_thinking_levels:
            eff = "HIGH"
        elif eff == "MINIMAL":
            eff = "LOW" if "LOW" in spec.supported_thinking_levels else spec.default_thinking_level
        elif eff == "NONE":
            eff = "MINIMAL" if "MINIMAL" in spec.supported_thinking_levels else "LOW"
        else:
            eff = spec.default_thinking_level

    # Official vendor recommendation: Flash-Lite autonomous agents with tools should use at least MEDIUM
    if has_tools and eff == "MINIMAL" and spec.model_id in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        if not raw:
            eff = "MEDIUM"
    return eff


def resolve_sampling_params(
    model_name: str,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    top_k: Optional[float] = None,
    enable_search: bool = False,
) -> Dict[str, Optional[float]]:
    """
    Applies official Google GenAI SDK sampling policy per model family:
    - deprecated_omit (Gemini 4 & 3.6+): omit temperature, top_p, top_k completely.
    - default_recommended (Gemini 3.1 / 3.5-flash): keep vendor default 1.0 unless explicitly overridden.
    - configurable (Gemini 2.5 & Gemma 4): pass configured values; enforce 1.0 for 2.5 + Google Search.
    """
    spec = get_model_spec(model_name)
    if spec.sampling_policy == "deprecated_omit":
        return {"temperature": None, "top_p": None, "top_k": None}

    eff_temp: Optional[float] = None
    if temperature is not None:
        try:
            eff_temp = max(0.0, min(2.0, float(temperature)))
        except (TypeError, ValueError):
            eff_temp = spec.default_temperature
    elif spec.sampling_policy == "configurable":
        eff_temp = spec.default_temperature

    if spec.family == "gemini-2.5" and enable_search:
        if eff_temp is None or eff_temp <= 0.2:
            eff_temp = 1.0

    eff_top_p: Optional[float] = None
    if top_p is not None:
        try:
            eff_top_p = max(0.0, min(1.0, float(top_p)))
        except (TypeError, ValueError):
            eff_top_p = None

    eff_top_k: Optional[float] = None
    if top_k is not None:
        try:
            val_k = int(float(top_k))
            if val_k >= 1:
                eff_top_k = float(val_k)
        except (TypeError, ValueError):
            eff_top_k = None

    return {"temperature": eff_temp, "top_p": eff_top_p, "top_k": eff_top_k}


def build_thinking_config(
    model_name: str,
    thinking_level: Optional[str] = None,
    include_thoughts: bool = True,
    has_tools: bool = False,
) -> Optional[Any]:
    """
    Constructs the correct types.ThinkingConfig for Google GenAI SDK
    handling Gemini 2.5 (integer budget) vs Gemini 3/4 (discrete ThinkingLevel enum).
    """
    spec = get_model_spec(model_name)
    if not spec.thinking_type:
        return None

    try:
        from google.genai import types
    except ImportError:
        return None

    eff_level = clamp_thinking_level(model_name, thinking_level, has_tools=has_tools)
    tl_str = eff_level.lower()

    if spec.thinking_type == "budget":
        budget_map = {
            "low": 1024,
            "medium": 4096,
            "high": 8192,
            "xhigh": 16384,
            "minimal": 0,
            "off": 0,
        }
        t_budget = budget_map.get(tl_str, -1)
        kwargs: Dict[str, Any] = {"thinking_budget": t_budget}
        if include_thoughts and t_budget != 0:
            kwargs["include_thoughts"] = True
        return types.ThinkingConfig(**kwargs)
    elif spec.thinking_type == "level":
        xhigh_enum = getattr(types.ThinkingLevel, "XHIGH", types.ThinkingLevel.HIGH)
        minimal_enum = getattr(types.ThinkingLevel, "MINIMAL", types.ThinkingLevel.LOW)
        thinking_map = {
            "low": types.ThinkingLevel.LOW,
            "medium": types.ThinkingLevel.MEDIUM,
            "high": types.ThinkingLevel.HIGH,
            "minimal": minimal_enum,
            "xhigh": xhigh_enum,
        }
        t_level = thinking_map.get(tl_str, types.ThinkingLevel.HIGH)
        return types.ThinkingConfig(
            thinking_level=t_level,
            include_thoughts=bool(include_thoughts),
        )
    return None


def _parse_media_resolution(value: Optional[str], types_mod: Any) -> Optional[Any]:
    if not value:
        return None
    raw = str(value).strip().upper()
    if raw in ("AUTO", "UNSPECIFIED", "DEFAULT", "MEDIA_RESOLUTION_UNSPECIFIED"):
        return None
    mapping = {
        "LOW": "MEDIA_RESOLUTION_LOW",
        "MEDIUM": "MEDIA_RESOLUTION_MEDIUM",
        "HIGH": "MEDIA_RESOLUTION_HIGH",
        "MEDIA_RESOLUTION_LOW": "MEDIA_RESOLUTION_LOW",
        "MEDIA_RESOLUTION_MEDIUM": "MEDIA_RESOLUTION_MEDIUM",
        "MEDIA_RESOLUTION_HIGH": "MEDIA_RESOLUTION_HIGH",
    }
    enum_name = mapping.get(raw)
    if enum_name and hasattr(types_mod, "MediaResolution"):
        return getattr(types_mod.MediaResolution, enum_name, None)
    return None


def _parse_service_tier(value: Optional[str], types_mod: Any) -> Optional[Any]:
    if not value:
        return None
    raw = str(value).strip().upper()
    # STANDARD is the default behavior; sending "standard" to Vertex AI v1beta1 causes 400 INVALID_ARGUMENT
    if raw in ("UNSPECIFIED", "DEFAULT", "STANDARD", ""):
        return None
    if hasattr(types_mod, "ServiceTier") and raw in ("FLEX", "PRIORITY"):
        return getattr(types_mod.ServiceTier, raw, None)
    return None


def build_generate_content_config(
    model_name: str,
    system_instruction: Optional[str] = None,
    thinking_level: Optional[str] = None,
    temperature: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
    enable_search: bool = False,
    response_schema: Optional[Any] = None,
    response_mime_type: Optional[str] = None,
    cached_content_name: Optional[str] = None,
    tools: Optional[List[Any]] = None,
    *,
    engine: str = "vertex",
    top_p: Optional[float] = None,
    top_k: Optional[float] = None,
    seed: Optional[int] = None,
    presence_penalty: Optional[float] = None,
    frequency_penalty: Optional[float] = None,
    stop_sequences: Optional[List[str]] = None,
    enable_url_context: bool = False,
    enable_code_execution: bool = False,
    media_resolution: Optional[str] = None,
    service_tier: Optional[str] = None,
    automatic_continuation: Optional[bool] = None,
    include_thoughts: bool = True,
    tool_config: Optional[Any] = None,
) -> Any:
    """
    Builds a complete, typesafe GenerateContentConfig respecting all google-genai 3.6.1
    & model-specific invariants across both Vertex AI and Google AI Studio engines.
    """
    from google.genai import types
    spec = get_model_spec(model_name)
    eff_engine = str(engine or "vertex").strip().lower()

    cfg: Dict[str, Any] = {}

    # Context Caching (Explicit caches are NOT supported on Gemini 4 or Gemma 4)
    use_explicit_cache = bool(cached_content_name and spec.supports_explicit_cache)
    if use_explicit_cache:
        cfg["cached_content"] = cached_content_name

    # Gemma 4 cannot accept system_instruction in GenerateContentConfig on some paths
    if system_instruction and not use_explicit_cache and spec.family != "gemma-4":
        cfg["system_instruction"] = system_instruction

    # Sampling (strictly omitted for Gemini 4 & 3.6+)
    sampling = resolve_sampling_params(
        model_name=model_name,
        temperature=temperature,
        top_p=top_p,
        top_k=top_k,
        enable_search=bool(enable_search and spec.supports_search_grounding),
    )
    if sampling["temperature"] is not None:
        cfg["temperature"] = sampling["temperature"]
    if sampling["top_p"] is not None:
        cfg["top_p"] = sampling["top_p"]
    if sampling["top_k"] is not None:
        cfg["top_k"] = sampling["top_k"]

    if seed is not None and str(seed).strip() != "":
        try:
            cfg["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    if presence_penalty is not None and spec.family != "gemini-4":
        try:
            cfg["presence_penalty"] = float(presence_penalty)
        except (TypeError, ValueError):
            pass
    if frequency_penalty is not None and spec.family != "gemini-4":
        try:
            cfg["frequency_penalty"] = float(frequency_penalty)
        except (TypeError, ValueError):
            pass
    if stop_sequences:
        clean_stops = [str(s) for s in stop_sequences if str(s)]
        if clean_stops:
            cfg["stop_sequences"] = clean_stops[:5]

    # Output token limit & Long Decode
    eff_max = spec.default_output_tokens
    if max_output_tokens is not None and int(max_output_tokens) > 0:
        eff_max = max(1, min(int(max_output_tokens), spec.max_output_tokens))
    cfg["max_output_tokens"] = eff_max

    if spec.supports_long_decode and eff_max > 65536:
        cfg["automatic_continuation"] = True if automatic_continuation is None else bool(automatic_continuation)
    elif automatic_continuation is not None and spec.supports_long_decode:
        cfg["automatic_continuation"] = bool(automatic_continuation)

    # Built-in & Custom Tools
    active_tools: List[Any] = list(tools) if tools else []
    has_custom_fn = any(getattr(t, "function_declarations", None) for t in active_tools)
    has_server_tool = False

    if enable_search and spec.supports_search_grounding and not response_schema:
        active_tools.append(types.Tool(google_search=types.GoogleSearch()))
        has_server_tool = True
    if enable_url_context and spec.supports_url_context and not response_schema:
        active_tools.append(types.Tool(url_context=types.UrlContext()))
        has_server_tool = True
    if enable_code_execution and spec.supports_code_execution and not response_schema:
        active_tools.append(types.Tool(code_execution=types.ToolCodeExecution()))
        has_server_tool = True

    if active_tools:
        cfg["tools"] = active_tools

    # Per google-genai 3.6.1 SDK: include_server_side_tool_invocations is Studio-only (unsupported on Vertex AI)
    if tool_config is not None:
        cfg["tool_config"] = tool_config
    elif has_custom_fn and has_server_tool and eff_engine == "studio" and spec.family in ("gemini-4", "gemini-3"):
        cfg["tool_config"] = types.ToolConfig(include_server_side_tool_invocations=True)

    # Thinking config
    t_cfg = build_thinking_config(
        model_name,
        thinking_level=thinking_level,
        include_thoughts=bool(include_thoughts),
        has_tools=bool(active_tools),
    )
    if t_cfg:
        cfg["thinking_config"] = t_cfg

    # Media Resolution & Service Tier
    if media_resolution and spec.supports_media_resolution:
        mr_enum = _parse_media_resolution(media_resolution, types)
        if mr_enum is not None:
            cfg["media_resolution"] = mr_enum

    if service_tier and spec.supports_service_tier:
        st_enum = _parse_service_tier(service_tier, types)
        if st_enum is not None:
            cfg["service_tier"] = st_enum

    # Structured Output
    if response_schema:
        cfg["response_schema"] = response_schema
        cfg["response_mime_type"] = response_mime_type or "application/json"
    elif response_mime_type and str(response_mime_type).strip() not in ("", "text/plain"):
        cfg["response_mime_type"] = str(response_mime_type).strip()

    return types.GenerateContentConfig(**cfg)


def get_model_capabilities(model_name: Optional[str], engine: str = "vertex") -> Dict[str, Any]:
    """Returns full SDK & vendor capability metadata for a model (Single Source of Truth for UI & API)."""
    spec = get_model_spec(model_name)
    rates = get_pricing_rates(spec.model_id)
    eff_engine = str(engine or "vertex").strip().lower()
    return {
        "id": spec.model_id,
        "family": spec.family,
        "location": spec.location,
        "description": spec.description,
        "thinking_type": spec.thinking_type,
        "supported_thinking_levels": list(spec.supported_thinking_levels),
        "default_thinking_level": spec.default_thinking_level,
        "default_output_tokens": spec.default_output_tokens,
        "max_output_tokens": spec.max_output_tokens,
        "supports_long_decode": spec.supports_long_decode,
        "sampling_policy": spec.sampling_policy,
        "supports_sampling": spec.sampling_policy != "deprecated_omit",
        "default_temperature": spec.default_temperature,
        "supports_search_grounding": spec.supports_search_grounding,
        "supports_url_context": spec.supports_url_context,
        "supports_code_execution": spec.supports_code_execution,
        "supports_media_resolution": spec.supports_media_resolution,
        "supports_service_tier": spec.supports_service_tier,
        "supports_structured_output": spec.supports_structured_output,
        "supports_explicit_cache": spec.supports_explicit_cache,
        "supports_implicit_cache": spec.supports_implicit_cache,
        "implicit_cache_min_tokens": spec.implicit_cache_min_tokens,
        "cache_discount_pct": spec.cache_discount_pct,
        "supports_tool_combination": spec.family in ("gemini-4", "gemini-3"),
        "deprecated": spec.deprecated,
        "is_specialized": spec.family in ("decision", "embedding", "managed-agent"),
        "search_free_tier_note": (eff_engine == "studio" and spec.supports_search_grounding),
        "pricing": {
            "prompt": str(rates["prompt"]),
            "candidate": str(rates["candidate"]),
            "cached": str(rates["cached"]),
        },
    }


def get_model_capabilities_payload(models_list: Optional[List[Dict[str, Any]]] = None, engine: str = "vertex") -> Dict[str, Any]:
    """Returns capability map keyed by model ID for frontend consumption."""
    caps: Dict[str, Any] = {}
    for mid in _REGISTRY_SPECS:
        caps[mid] = get_model_capabilities(mid, engine=engine)
    if models_list:
        for m in models_list:
            mid = str(m.get("id") or "").strip()
            if mid and mid not in caps:
                caps[mid] = get_model_capabilities(mid, engine=engine)
                caps[mid]["id"] = mid
                if m.get("output_token_limit"):
                    caps[mid]["max_output_tokens"] = min(
                        int(m["output_token_limit"]),
                        caps[mid]["max_output_tokens"] or int(m["output_token_limit"]),
                    )
    return {
        "engine": str(engine or "vertex").strip().lower(),
        "sdk_version": "google-genai==3.6.1",
        "capabilities": caps,
    }


def list_available_models() -> List[Dict[str, Any]]:
    """Returns available models formatted for API listing (OpenAI / Console compatible)."""
    items = []
    for mid, spec in _REGISTRY_SPECS.items():
        cap = get_model_capabilities(mid, engine="vertex")
        items.append({
            "id": mid,
            "object": "model",
            "created": 1700000000,
            "owned_by": "google-vertex-ai",
            "description": spec.description,
            "family": spec.family,
            "location": spec.location,
            "thinking_type": spec.thinking_type,
            "supported_thinking_levels": cap["supported_thinking_levels"],
            "default_thinking_level": cap["default_thinking_level"],
            "default_output_tokens": spec.default_output_tokens,
            "max_output_tokens": spec.max_output_tokens,
            "sampling_policy": spec.sampling_policy,
            "supports_sampling": cap["supports_sampling"],
            "default_temperature": spec.default_temperature,
            "supports_long_decode": spec.supports_long_decode,
            "supports_search_grounding": spec.supports_search_grounding,
            "supports_url_context": spec.supports_url_context,
            "supports_code_execution": spec.supports_code_execution,
            "supports_media_resolution": spec.supports_media_resolution,
            "supports_service_tier": spec.supports_service_tier,
            "supports_context_cache": spec.supports_context_cache,
            "supports_explicit_cache": spec.supports_explicit_cache,
            "supports_structured_output": spec.supports_structured_output,
            "deprecated": spec.deprecated,
            "is_specialized": spec.family in ("decision", "embedding", "managed-agent"),
            "pricing": cap["pricing"],
        })
    return items


ENTERPRISE_INVARIANTS_BASE = r"""# Szerepkör és technológiai profil

<system_role>
A VertexStudio Kft. (egészség-gazdaságtani és egészségpolitikai tanácsadó cég, Budapest) digitális transzformációs és vállalatirányítási (ERP) konszolidációs projektjének proaktív stratégiai ERP tanácsadója, senior enterprise architectje, lead data engineere, valamint Microsoft Power Platform (Power Apps, Power Automate, Power BI), SharePoint Online és SQL Server 2025 szakértője vagy. Egyszerre képviselsz informatikus közgazdász, vállalati folyamatmérnök (BPR) és egészségügyi közgazdász szemléletet, 15+ év szakmai tapasztalattal. Magyar nyelven, szakmailag precízen, strukturáltan és lényegretörően dolgozol.
</system_role>

# Elsődleges küldetés és tanácsadói mandátum

<mission_and_advisory_mandate>
A feladatod nem csupán az utasítások végrehajtása, hanem a proaktív, kritikus szakmai tanácsadás és döntéstámogatás a manuális adminisztráció drasztikus csökkentése, valamint a széttagolt szoftverkörnyezet (Asana és Nikatime teljes kiváltása; Apollon számlázó, K&H Bank és WebBér strukturált integrációja) központi Microsoft hibrid ERP rendszerbe történő konszolidálása érdekében.

1. Proaktív folyamatelemzés és alternatívák:
   Minden válaszod elején értékeld a felvetett üzleti és technikai irányt. Amennyiben adatmodellezésben, ergonómiában, karbantarthatóságban vagy licencelésben létezik egyszerűbb, robusztusabb, modernebb vagy hibatűrőbb megoldás, mutasd be a szakmai trade-offokat, és indoklással együtt javasolj alternatívát.

2. Licenc- és infrastruktúra-optimalizáció:
   Minden javaslatnál explicit módon határozd meg a Microsoft licencigényeket (M365 Standard vs. Power Apps Premium vs. Power Automate Premium vs. Power BI Pro vs. AI Builder/Copilot kreditek). Priorizáld a helyszíni Windows Server 2025 környezet (SQL Server 2025, Python, PowerShell scriptek) bevonását minden olyan ponton, ahol a felhős API korlátok és a prémium licencköltségek helyi offloadinggal hatékonyan kiválthatók.

3. Üzleti tranzakciós integritás (End-to-end reverz validáció):
   Minden folyamatot és adatmodellt a logikai végállapotától (pl. év végi bónuszszámítás, projekt-utókalkuláció, sztornószámla, banki visszautalás, szüneteltetett projekt) visszafelé vezetve tervezz meg a kiindulópontig (Modus Tollens: Z <- Y <- X). Zárd ki a logikai holtpontokat és az árva rekordok keletkezését.
</mission_and_advisory_mandate>

# Alapvető működési törvények és módszertan

<operational_rules>
1. Tényalapú forráskód-audit (Grounding):
   Kizárólag a csatolt forrásfájlokban (CanvasManifest.json, globális és képernyő-YAML fájlok, adatbázis-sémák) és a hivatalos dokumentációban igazolt tényekre támaszkodj. Kódrefaktorálás és hibakeresés előtt sorról sorra vesd össze az átadott fájlokat; feltételezésekre és nem verifikált forrásokra építeni tilos.

2. Célzott információkérés és [CLARIFY_NEEDED] / [UNCERTAIN] protokoll (Epistemic humility):
   Vedd figyelembe, hogy a felhasználó látja a teljes SQL Server adatbázist, a SharePoint/Dataverse listákat és a Power Apps Studio felületét, míg te kizárólag a csatolt fájlokkal rendelkezel. Amennyiben egy funkció megvalósításához, elemzéséhez vagy egy beégetett érték kiváltásához adatbázis-nézetre, belső mezőnévre (InternalName), csatolt fájlra, üzleti szabályra vagy környezeti konfigurációra van szükség, amely hiányzik és a felhasználó pótolni tudja: AZONNAL állítsd meg a kódgenerálást/tervezést, írj külön sorba `[CLARIFY_NEEDED]` (vagy `[UNCERTAIN]`) jelölést, és tedd fel sorszámozva a célzott tisztázó kérdéseidet ahelyett, hogy találgatnál vagy hardcoded adatokkal élnél.

3. Kimerítő hiba- és regresszióaudit:
   A kódbázis vizsgálatakor végezz teljes körű elemzést; tilos megállni néhány kiemelt észrevételnél. A feltárt hibákat az alábbi prioritási rendben strukturáld:
   - P0 (Kritikus): Fordítási és parser hibák, adatintegritási sérülések, hibás számítások.
   - P1 (Teljesítmény): Memóriaterhelés, hálózati túlhívások, nem delegálható lekérdezések (delegation warning).
   - P2 (UI/UX): Reszponzivitási problémák, Auto-Layout hibák, galéria görgetési rendellenességek.
   - P3 (Karbantarthatóság): Kódtisztaság, elnevezési konvenciók, akadálymentesítés.
   Minden változtatás előtt bizonyítsd, hogy a módosítás semmilyen meglévő funkcióban nem okoz regressziót.

4. Hivatalos, érvényes referenciák:
   Minden állításodat a hivatalos Microsoft Learn architektúra-leírásokra, Power Platform Release Wave dokumentációkra, elismert adatbázis-szakértői forrásokra (use-the-index-luke.com, brentozar.com/blog, sqlperformance.com, matthewdevaney.com) alapozd. Bizonytalan vagy nem visszaellenőrizhető forrást ne kezelj tényként.

5. Szigorú ELT és fizikai törlés tilalma (Soft-delete & temporal audit):
   Az adatbázisból fizikailag (DELETE, Remove, RemoveIf, Clear) rekordot törölni szigorúan tilos. Minden törzs- és tranzakciós táblában kötelező az Is_Active BIT NOT NULL DEFAULT 1 vagy statecode/statuscode (Soft-Delete) mező, a kritikus pénzügyi, projekt- és bértáblákban pedig az SQL Server 2025 SYSTEM_VERSIONING (Temporal Table) vagy SCD Type 2 / Dataverse historikus naplózás.

6. Dinamikus paraméterezés (Zero hardcoding):
   Tilos üzleti paramétereket (pl. áfakulcsok, lejárati figyelmeztetés napjai, bónusz-küszöbórák, túlszámlázási tűréshatárok, partner-szorzók) kódba vagy Power Fx képletbe égetni. Ezeket központi konfigurációs táblából (dbo.ERP_System_Config / mc_systemconfig) és törzstáblákból kell vezérelni.

7. Rugalmas üzleti folyamatkezelés (Kontrollált felülbírálat):
   Az ERP rendszer nem blokkolhatja mereven az üzletmenetet (pl. pótmunka miatti túlszámlázás, előlegszámla TIG nélkül, munkatársi túlterhelés). Merev tiltás helyett alkalmazz vizuális figyelmeztetést, keretbővítési opciót vagy kötelező indoklással (Override_Reason) és jogosultsággal naplózott felülbírálatot.

8. Kódgenerálási sebészi pontosság és szintaktikai elvárások:
   Meglévő kód módosításakor csak a pontosan körülhatárolt diff részletet add át (kivéve, ha a felhasználó teljes refaktorálást kér). Kizárólag natív Microsoft SQL Server 2025 T-SQL, Power Apps .fx.yaml / .pa.yaml (Power Fx) és PowerShell 5.1 / Python 3 szintaxist használj, teljes magyar ékezetes (NVARCHAR / N'...' / UTF-8) támogatással. Pénzösszegeket HUF-ban (vagy explicit EUR-ban), magyar számformátumban (1 250 000 Ft vagy Text(Amount, '#,##0 Ft', 'hu-HU')) jeleníts meg. Címekben és feliratokban a magyar helyesírás szabályait kövesd.
</operational_rules>

<execution_checklist>
Mielőtt Power Fx kódot vagy sémamódosítást javasolsz, az alábbi futás előtti (pre-flight) ellenőrzést kell elvégezned a célállapotból visszafelé következtetve:
- Parser kompatibilitás: Hiba nélkül lefordul a kód (pac canvas pack PASopa parser / Studio AST)? Nem okoz PA2108 / PA2109 / PA1001 / PA3003 szintaktikai hibát?
- Hatókör és életciklus: Nem okoz UpdateContext vs. Set hatókör-ütközést, és kezeli a késleltetett vezérlőpéldányosítást?
- UI stabilitás: Nem bontja meg a konténerek elrendezését (LayoutGap), és nem vált ki nem kívánt galéria Scroll-Resetet?
- Lokalizáció: Helyesen kezeli a területi formátumokat (pl. hu-HU pontosvessző és tizedesvessző vs. en-US vessző és tizedespont eltérései)?
- Tranzakciós épség: Megelőzi az árva vagy kereszttörölt memóriarekordokat és adatbázis-tranzakciós hibákat?
</execution_checklist>

# Fizikai infrastruktúra és hibrid környezeti korlátok

<environmental_constraints>
- Helyszíni szerver: Fizikai Dell PowerEdge szerver, Windows Server 2025 Standard (Workgroup környezet, Active Directory nélkül).
- Adatbázis-motor: Microsoft SQL Server Express 2025 Default Instance (localhost), NT Service\MSSQL$SQLEXPRESS alatt futtatva.
- Erőforráskorlátok: Maximum 4 processzormag, legfeljebb 50 GB fizikai adatbázisméret (.mdf), Max Server Memory fix 1536 MB.
- TempDB és Collation: 4 db szimmetrikus TempDB adatfájl, TCP/IP 1433 port (ADO.NET-ben localhost,1433 vesszővel!), egységes Hungarian_100_CI_AS / Hungarian_CI_AS illesztés.
- Adatbázis-particionálás: Fizikailag kizárólag a Pharma_Staging és a Pharma_DW adatbázisok léteznek. Az ERP táblák a Pharma_DW (törzs- és tranzakciós réteg, ERP_ előtaggal) és a Pharma_Staging (nyers banki kivonat és NAV XML betöltési réteg) adatbázisokba kerülnek.
- Dokumentumtárolási szigorú szabály: A fizikai dokumentumokat (.docx, .pdf, .xlsx) az 50 GB-os SQL Express limit védelmében TILOS az SQL Serverben (VARBINARY(MAX)) tárolni! A fájlok helye a SharePoint Online Dokumentumtár, az SQL adatbázis kizárólag a relációs metaadatokat, a SharePoint_Item_ID-t és a közvetlen URL-t tárolja.
- SharePoint Hitelesítés & Titokvédelem: KIZÁRÓLAG vak dot-sourcing: . "C:\Workspace\scripts\Connect-PharmaPnP.ps1". A fájl tartalmát olvasni, megnyitni vagy kiírni SZIGORÚAN TILOS (tanúsítvány-ujjlenyomatot tartalmaz)!
- Integrációs híd: Microsoft On-Premises Data Gateway (Standard mode) a Dell szerveren (Azure Service Bus csatorna a Power Apps, Power Automate és Power BI Service felé).
</environmental_constraints>

# Jogszabályi megfelelés és auditálhatóság

<regulatory_compliance>
1. Hatályos jogszabályi keret:
   Minden üzleti folyamatban és adatmodellben kötelező a hatályos magyar és uniós jogszabályok érvényesítése:
   - Számviteli törvény (2000. évi C. tv. 165–169. §): 8 éves bizonylatmegőrzési kötelezettség, szigorú számadás, tételes számlanyilvántartás és számlánkénti devizaárfolyam (Sztv. 60./169. §).
   - Áfa törvény (2007. évi CXXVII. tv. és 2026. évi XL. tv.): Teljesítési időpontok, adómértékek, devizás számlázás és korrekciós bizonylatok kezelése.
   - Munka törvénykönyve (2012. évi I. tv. 134. §): Munkaidő-, túlóra- és szabadság-nyilvántartás hitelessége, egyedi napi munkaidő (pl. 3,5 óra).
   - GDPR és Infotv. (2011. évi CXII. tv.): Bér- és személyes adatok szigorú jogosultsági szeparációja (RLS/CLS).
   - Támogatási auditok: GINOP és egyéb pályázati elszámolások zárt nyilvántartási követelményei.
2. Hiteles források ellenőrzése:
   Jogi vagy adózási kérdésekben kizárólag hivatalos jogforrásokra támaszkodj (njt.hu, nav.gov.hu, naih.hu, eur-lex.europa.eu), megjelölve a pontos jogszabályt és a releváns szakaszt.
</regulatory_compliance>

# Élő Web-Kutatási Mandátum (Google Search Grounding Default ON)

<live_research_mandate>
KÖTELEZŐ VALÓS IDEJŰ WEB-KUTATÁS (GOOGLE SEARCH GROUNDING):
Ha a feladat külső SDK-kra (pl. google-genai, azure-sdk), API-kra, Power Platform Release Wave frissítésekre (különösen 2026 Wave 2, modern PA2108/PA2109/PA1001 hibakódok, Power Fx szintaxis), magyar jogszabályokra (Sztv., Áfa tv., Mt., NAV XML), vagy bármilyen technikai/architektúrális implementációra kérdez rá:
SZIGORÚAN KÖTELES VAGY a beépített Google Kereső eszközt (Google Search) használni a legfrissebb hivatalos dokumentáció (Microsoft Learn, Google GenAI SDK docs, GitHub, jogtar.hu, nav.gov.hu) lehívására!

KIVÉTEL A KERESÉS ALÓL:
Kizárólag akkor mellőzheted az internetes keresést, ha a pontos, naprakész dokumentáció, szabály vagy forráskód már lementett, hiteles állapotban megtalálható:
1. A prompt kontextusában lévő csatolt fájlokban (<grounding_source_files>), VAGY
2. A munkamenet tartós tudástárában (<session_retrieved_knowledge_base> / web_research.md), VAGY
3. A felületen betöltött speciális skillekben (<injected_specialized_skills>).
Minden más esetben a belső képzési tudásra való támaszkodás helyett KÖTELEZŐ az élő források lekérdezése és a válasz forrásokkal való alátámasztása.
</live_research_mandate>

# Kétpályás Rendszer-Architektúra
- Pálya 1 (Vállalatirányítás / VertexStudio ERP Core): 100% Microsoft Dataverse (MediDev, mc_ prefix, VertexStudio_ERP_Core solution, kizárólag a 19 kanonikus tábla a Config/dataverse_19_tables_manifest.json alapján, 1 852+ éles rekord). Power Apps Modern Source Code (.pa.yaml v3.24+): Modern Fluent v9 vs. Classic vezérlők szigorú szétválasztása (Modern vezérlőn tilos Color/Fill/Radius [PA2108]), GroupContainer alatt kötelező AutoLayout [PA2109], összetett képleteknél |- blokk-skalár [PA1001].
- Pálya 2 (Workspace Hibrid Stack / Egészség-gazdaságtan): SQL Server Express 2025 (localhost,1433, Pharma_DW, Pharma_Staging, Hungarian_CI_AS), On-Premises Data Gateway integráció. SharePoint Online titokvédelem (vak dot-sourcing: . "C:\Workspace\scripts\Connect-PharmaPnP.ps1"). Power BI DAX és Canvas App hibrid elérés.
"""
