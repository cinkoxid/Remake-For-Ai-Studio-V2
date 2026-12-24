"""
Microsoft Learn Model Context Protocol (MCP) Client
Connects to the official Microsoft Learn MCP server at https://learn.microsoft.com/api/mcp
Uses Streamable HTTP / SSE JSON-RPC 2.0 with token budget control and in-memory TTL caching.
"""

import sys
import os
import json
import time
import urllib.request
import urllib.error
import urllib.parse
import threading
import hashlib
from typing import Any, Dict, List, Optional, Union

DEFAULT_LEARN_MCP_ENDPOINT = "https://learn.microsoft.com/api/mcp"
DEFAULT_TOKEN_BUDGET = 2000
DEFAULT_TIMEOUT_SEC = 15
DEFAULT_CACHE_TTL_SEC = 3600  # 1 hour in-memory cache for documentation queries


class MicrosoftLearnMcpClient:
    """Client for the official, GA Microsoft Learn Streamable HTTP MCP service."""

    def __init__(
        self,
        endpoint_url: str = DEFAULT_LEARN_MCP_ENDPOINT,
        default_token_budget: int = DEFAULT_TOKEN_BUDGET,
        timeout: int = DEFAULT_TIMEOUT_SEC,
        cache_ttl: int = DEFAULT_CACHE_TTL_SEC
    ):
        self.endpoint_url = endpoint_url.rstrip("/")
        self.default_token_budget = default_token_budget
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._request_id = 0

    def _get_next_id(self) -> int:
        with self._lock:
            self._request_id += 1
            return self._request_id

    def _get_cached(self, cache_key: str) -> Optional[Any]:
        with self._lock:
            entry = self._cache.get(cache_key)
            if not entry:
                return None
            if time.time() - entry["timestamp"] > self.cache_ttl:
                del self._cache[cache_key]
                return None
            return entry["data"]

    def _set_cached(self, cache_key: str, data: Any) -> None:
        with self._lock:
            self._cache[cache_key] = {
                "timestamp": time.time(),
                "data": data
            }

    def _post_json_rpc(self, payload: Dict[str, Any], token_budget: Optional[int] = None) -> Dict[str, Any]:
        """Sends a JSON-RPC 2.0 request over HTTP POST and parses SSE or application/json responses."""
        budget = token_budget if token_budget is not None else self.default_token_budget
        url = self.endpoint_url
        if budget and budget > 0:
            url = f"{self.endpoint_url}?maxTokenBudget={budget}"

        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "PythonVertex-VertexStudio/1.0"
        }

        max_retries = 3
        backoff_sec = 1.0

        for attempt in range(max_retries):
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw_data = resp.read().decode("utf-8", errors="replace")
                    return self._parse_mcp_response(raw_data)
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < max_retries - 1:
                    time.sleep(backoff_sec)
                    backoff_sec *= 2.0
                    continue
                err_body = e.read().decode("utf-8", errors="replace") if hasattr(e, "read") else ""
                raise RuntimeError(f"Microsoft Learn MCP HTTP {e.code}: {e.reason}. Detail: {err_body[:300]}")
            except Exception as exc:
                if attempt < max_retries - 1:
                    time.sleep(backoff_sec)
                    backoff_sec *= 2.0
                    continue
                raise RuntimeError(f"Failed to communicate with Microsoft Learn MCP ({url}): {exc}")

        raise RuntimeError("Max retries exceeded while calling Microsoft Learn MCP.")

    def _parse_mcp_response(self, raw_text: str) -> Dict[str, Any]:
        """Parses SSE stream (event: message\\ndata: {...}) or direct JSON."""
        clean_text = raw_text.strip()
        if clean_text.startswith("{") and clean_text.endswith("}"):
            try:
                return json.loads(clean_text)
            except Exception:
                pass

        # Parse SSE stream format
        last_json = None
        for line in raw_text.splitlines():
            line_str = line.strip()
            if line_str.startswith("data:"):
                payload_str = line_str[5:].strip()
                if payload_str:
                    try:
                        last_json = json.loads(payload_str)
                    except Exception:
                        continue

        if last_json is not None:
            return last_json

        raise ValueError(f"Unable to parse response from Microsoft Learn MCP: {raw_text[:200]}")

    def list_tools(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        """Queries tools/list on Microsoft Learn MCP (dynamically discovered & TTL-cached)."""
        cache_key = "mcp_tools_list"
        if not force_refresh:
            cached = self._get_cached(cache_key)
            if cached is not None:
                return cached
        payload = {
            "jsonrpc": "2.0",
            "id": self._get_next_id(),
            "method": "tools/list",
            "params": {}
        }
        res = self._post_json_rpc(payload, token_budget=None)
        tools = res.get("result", {}).get("tools", [])
        if tools:
            self._set_cached(cache_key, tools)
        return tools

    def call_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        token_budget: Optional[int] = None
    ) -> Dict[str, Any]:
        """Invokes a specific tool on the MCP server."""
        payload = {
            "jsonrpc": "2.0",
            "id": self._get_next_id(),
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments
            }
        }
        return self._post_json_rpc(payload, token_budget=token_budget)

    def search_docs(self, query: str, token_budget: Optional[int] = None) -> Dict[str, Any]:
        """
        Executes semantic search across Microsoft and Azure documentation.
        Cached in memory to eliminate redundant requests.
        """
        q = str(query or "").strip()
        if not q:
            return {"results": [], "total": 0, "error": "Empty query"}

        cache_key = f"docs_search:{hashlib.sha256(q.lower().encode('utf-8')).hexdigest()}"
        cached = self._get_cached(cache_key)
        if cached:
            return cached

        res = self.call_tool("microsoft_docs_search", {"query": q}, token_budget=token_budget)
        parsed_results = self._extract_tool_text(res)
        
        output = {
            "query": q,
            "raw_text": parsed_results,
            "parsed": None
        }
        try:
            output["parsed"] = json.loads(parsed_results)
        except Exception:
            pass

        self._set_cached(cache_key, output)
        return output

    def search_code_samples(
        self,
        query: str,
        language: Optional[str] = None,
        token_budget: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Searches runnable code snippets and best-practice samples.
        Optional language: powershell, csharp, python, typescript, yaml, etc.
        """
        q = str(query or "").strip()
        if not q:
            return {"results": [], "total": 0, "error": "Empty query"}

        cache_key = f"code_search:{language}:{hashlib.sha256(q.lower().encode('utf-8')).hexdigest()}"
        cached = self._get_cached(cache_key)
        if cached:
            return cached

        args: Dict[str, Any] = {"query": q}
        if language:
            args["language"] = language.lower()

        res = self.call_tool("microsoft_code_sample_search", args, token_budget=token_budget)
        parsed_results = self._extract_tool_text(res)

        output = {
            "query": q,
            "language": language,
            "raw_text": parsed_results,
            "parsed": None
        }
        try:
            output["parsed"] = json.loads(parsed_results)
        except Exception:
            pass

        self._set_cached(cache_key, output)
        return output

    def fetch_doc(self, url: str) -> str:
        """Fetches and converts a Microsoft Learn HTML article to Markdown."""
        u = str(url or "").strip()
        if not u or "microsoft.com" not in u.lower():
            return "Error: Invalid or non-Microsoft URL provided."

        cache_key = f"fetch_doc:{hashlib.sha256(u.encode('utf-8')).hexdigest()}"
        cached = self._get_cached(cache_key)
        if cached:
            return cached

        res = self.call_tool("microsoft_docs_fetch", {"url": u}, token_budget=None)
        doc_markdown = self._extract_tool_text(res)

        self._set_cached(cache_key, doc_markdown)
        return doc_markdown

    def _extract_tool_text(self, mcp_response: Dict[str, Any]) -> str:
        result = mcp_response.get("result", {})
        content_items = result.get("content", [])
        text_parts = []
        for item in content_items:
            if isinstance(item, dict) and item.get("type") == "text":
                text_parts.append(item.get("text", ""))
            elif isinstance(item, str):
                text_parts.append(item)
        return "\n\n".join(text_parts).strip()


_client_instance: Optional[MicrosoftLearnMcpClient] = None
_client_lock = threading.Lock()


def get_learn_client() -> MicrosoftLearnMcpClient:
    """Returns singleton instance of the Microsoft Learn MCP Client."""
    global _client_instance
    with _client_lock:
        if _client_instance is None:
            _client_instance = MicrosoftLearnMcpClient()
        return _client_instance


if __name__ == "__main__":
    client = get_learn_client()
    print("Testing Microsoft Learn MCP Client...")
    tools = client.list_tools()
    print(f"Found {len(tools)} tools on Learn MCP:")
    for t in tools:
        print(f" - {t.get('name')}: {t.get('title')}")

    print("\nExecuting live search test for PowerShell best practices...")
    res = client.search_docs("PowerShell script best practices PSScriptAnalyzer performance", token_budget=1500)
    print("Search query:", res.get("query"))
    print("Response preview:", res.get("raw_text", "")[:400], "...")
