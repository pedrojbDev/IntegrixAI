import asyncio
from collections import Counter
import re

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import Settings
from ...models.vapi_call_cost import VapiCallCost

_VAPI_ASSISTANT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def get_scoped_assistant_labels(
    session: Session, settings: Settings, tenant_id: str | None,
) -> dict[str, str | None]:
    """Include mapped assistants and assistants in the authorized call history."""
    labels = {
        assistant_id: None
        for assistant_id, owner in settings.tenant_assistant_map.items()
        if tenant_id is None or owner == tenant_id
    }
    stored_label = func.coalesce(
        VapiCallCost.raw_call_json["assistant"]["name"].as_string(),
        VapiCallCost.raw_call_json["assistantName"].as_string(),
    )
    stmt = (
        select(VapiCallCost.assistant_id, func.max(stored_label))
        .where(
            VapiCallCost.tenant_id.is_not(None),
            VapiCallCost.assistant_id.is_not(None),
            VapiCallCost.assistant_id != "",
        )
        .group_by(VapiCallCost.assistant_id)
    )
    if tenant_id is not None:
        stmt = stmt.where(VapiCallCost.tenant_id == tenant_id)
    labels.update(session.execute(stmt).tuples().all())
    return labels


async def _vapi_labels(settings: Settings, assistant_ids: set[str]) -> dict[str, str]:
    if not settings.vapi_api_key or not assistant_ids:
        return {}
    names: dict[str, str] = {}
    async with httpx.AsyncClient(
        base_url=settings.vapi_base_url.rstrip("/") + "/",
        headers={"Authorization": f"Bearer {settings.vapi_api_key}"},
        timeout=2.5,
    ) as client:
        slots = asyncio.Semaphore(8)

        async def fetch_name(assistant_id: str) -> None:
            async with slots:
                try:
                    response = await client.get(f"assistant/{assistant_id}")
                    response.raise_for_status()
                    record = response.json()
                except (httpx.HTTPError, ValueError):
                    return
                if isinstance(record, dict) and record.get("id") == assistant_id:
                    name = record.get("name")
                    if isinstance(name, str) and name.strip():
                        names[assistant_id] = name

        try:
            async with asyncio.timeout(3):
                await asyncio.gather(*(fetch_name(assistant_id) for assistant_id in assistant_ids))
        except TimeoutError:
            pass
    return names


async def list_assistant_options(
    labels: dict[str, str | None], settings: Settings, tenant_id: str | None,
) -> list[dict[str, str]]:
    current_ids = {
        assistant_id for assistant_id in labels
        if _VAPI_ASSISTANT_ID.fullmatch(assistant_id)
        and (tenant_id is None or settings.tenant_assistant_map.get(assistant_id, tenant_id) == tenant_id)
    }
    current_labels = await _vapi_labels(settings, current_ids)
    names = {
        assistant_id: " ".join((current_labels.get(assistant_id) or label or "").split())[:120]
        or f"Assistente {assistant_id[-8:]}"
        for assistant_id, label in labels.items()
    }
    duplicates = Counter(name.casefold() for name in names.values())
    return [
        {"id": assistant_id, "name": f"{name} ({assistant_id[-8:]})" if duplicates[name.casefold()] > 1 else name}
        for assistant_id, name in sorted(names.items(), key=lambda item: (item[1].casefold(), item[0]))
    ]
