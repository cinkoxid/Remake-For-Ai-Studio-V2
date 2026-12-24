# -*- coding: utf-8 -*-
"""
VertexSchemas.py - Pydantic Strukturált Kimeneti Sémák a Vertex AI Gemini Modellekhez.
Biztosítja a típusos, zero-hallucination JSON válaszokat (response_schema)
az ágensek közötti kézfogásokhoz és automatizált auditokhoz.
"""

from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class ClarificationSuggestionsSchema(BaseModel):
    """Kattintható tisztázó kérdések és döntési opciók sémája menet közbeni beavatkozáshoz."""
    suggestions: List[str] = Field(
        default_factory=list,
        description="Legfeljebb 3-4 rövid, célzott tisztázó kérdés vagy javaslat (max 80 karakter/db)."
    )


class ImplementationContractSchema(BaseModel):
    """Szigorú, gépileg feldolgozható implementációs szerződés (Implementation Contract)."""
    contract_id: str = Field(description="A szerződés egyedi azonosítója, pl. contract_20261130_001")
    mode: str = Field(description="Pipeline üzemmód: coding_v2, patch_v2, ensemble_audit, pa_yaml_audit")
    target_files: List[str] = Field(description="A módosítandó vagy létrehozandó fájlok abszolút vagy relatív útvonalai")
    decisions: List[str] = Field(description="Meghozott építészeti és üzleti döntések pontjai (D1..Dn)")
    clarifications_resolved: List[str] = Field(default_factory=list, description="Megválaszolt vagy feloldott pontosítások")
    uncertainties: List[str] = Field(default_factory=list, description="Fennmaradó bizonytalanságok vagy opcionális kérdések")
    verification_command: str = Field(description="A módosítás sikerességét igazoló futtatható PowerShell vagy bash ellenőrző parancs")
    summary: str = Field(description="Rövid vezetői összefoglaló a megvalósításról")


class CodeAuditResultSchema(BaseModel):
    """Determinisztikus kódaudit eredmény struktúra."""
    passed: bool = Field(description="True ha nincs blokkoló (P0) hiba")
    compiler_safe: bool = Field(default=True, description="True ha a syntax / AST / PA fordítás hiba nélkül lefut")
    critical_errors: List[str] = Field(default_factory=list, description="P0 kritikus fordítási vagy adatintegritási hibák")
    warnings: List[str] = Field(default_factory=list, description="P1 teljesítmény és delegálási figyelmeztetések")
    ui_ux_issues: List[str] = Field(default_factory=list, description="P2 AutoLayout, reszponzivitási és galéria hibák")
    recommendations: List[str] = Field(default_factory=list, description="P3 tisztasági és refaktorálási javaslatok")


class SwarmAgentTurnSchema(BaseModel):
    """Ágensek közötti strukturált kézfogási üzenet."""
    agent_name: str = Field(description="Az ágens neve, pl. Lead Architect, Dataverse Engineer, Code Auditor")
    phase: int = Field(description="Swarm fázis sorszáma: 1, 2, 3 vagy 4")
    status: str = Field(description="Állapot: SUCCESS, REVISE_NEEDED, BLOCKED, COMPLETED")
    findings: List[str] = Field(default_factory=list, description="Fő megállapítások")
    artifacts_produced: List[str] = Field(default_factory=list, description="Elkészített fájlok vagy YAML blokkok")
    next_step_directive: Optional[str] = Field(default=None, description="Utasítás a következő fázis ágensének")
