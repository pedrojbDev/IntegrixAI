import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.ops.cost_sync_service import QUESTION_QUALITY_KEY
from app.core.ops.dashboard_service import _floor_bucket, get_costs, get_health, get_overview, get_resilience, get_tools
from app.core.ops.report_service import build_operational_report_pdf
from app.db import Base
from app.models.call_event import CallEvent
from app.models.exchange_rate import ExchangeRate
from app.models.ops_sync_state import OpsSyncState
from app.models.tool_invocation import ToolBusinessErrorAttempt
from app.models.vapi_call_cost import VapiCallCost


class DashboardServiceTests(unittest.TestCase):
    def test_intervals_use_full_brasilia_time(self):
        instant = datetime(2026, 12, 15, 1, 49, 30, tzinfo=timezone.utc)
        for minutes, expected in [(5, "15 01:45"), (60, "15 01:00"), (360, "14 21:00"), (1440, "14 03:00")]:
            with self.subTest(minutes=minutes):
                self.assertEqual(_floor_bucket(instant, minutes).strftime("%d %H:%M"), expected)

    def _session_local(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        return sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def test_custom_range_excludes_later_events_and_other_tenants(self) -> None:
        session_local = self._session_local()
        since = datetime(2026, 1, 10, tzinfo=timezone.utc)
        until = datetime(2026, 1, 12, tzinfo=timezone.utc)
        with session_local() as session:
            for tenant, call_id, created_at in (
                ("tenant_a", "inside", since + timedelta(hours=12)),
                ("tenant_a", "later", until),
                ("tenant_b", "other", since + timedelta(hours=12)),
            ):
                session.add(CallEvent(
                    tenant_id=tenant,
                    call_id=call_id,
                    tool_call_id=call_id,
                    tool_name="search_providers",
                    event_type="tool_completed",
                    ok=True,
                    final_state="RESOLVIDA_AUTOMATICO",
                    created_at=created_at,
                ))
                session.add(VapiCallCost(
                    call_id=call_id,
                    tenant_id=tenant,
                    to_number="+5511999999999",
                    started_at=created_at,
                    assistant_id="assistant_1",
                    is_verified=True,
                    cost_total_usd=1.0,
                ))
            session.commit()
            kwargs = dict(window="custom", tenant_id="tenant_a", assistant_id=None,
                          start_at=since, end_at=until)
            overview = get_overview(session, **kwargs)
            costs = get_costs(session, **kwargs)
            tools = get_tools(session, **kwargs)
            health = get_health(session, **kwargs)
            resilience = get_resilience(session, **kwargs)
        self.assertEqual(1, overview["kpis"]["total_calls"])
        self.assertEqual(1, costs["summary"]["vapi_calls"])
        self.assertEqual(1, tools["items"][0]["total_calls"])
        self.assertEqual(1, health["counters"]["total_calls"])
        self.assertEqual(1, resilience["summary"]["total_calls"])

    def test_health_and_resilience_surface_operational_signals(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        with session_local() as session:
            session.add_all(
                [
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="call_1",
                        tool_call_id="tc_1",
                        tool_name="search_providers",
                        event_type="tool_completed",
                        final_state="RESOLVIDA_AUTOMATICO",
                        ok=True,
                        duration_ms=1200,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=5),
                    ),
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="call_2",
                        tool_call_id="tc_2",
                        tool_name="search_providers",
                        event_type="tool_completed",
                        final_state="TRANSFERIDA_HUMANO",
                        ok=False,
                        duration_ms=2400,
                        error_code="VALIDATION",
                        payload_masked={},
                        created_at=now - timedelta(minutes=4),
                    ),
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="call_1",
                        tool_call_id="tc_1",
                        tool_name="search_providers",
                        event_type="idempotency_hit",
                        final_state="RESOLVIDA_AUTOMATICO",
                        ok=True,
                        duration_ms=0,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=2),
                    ),
                    ToolBusinessErrorAttempt(
                        tenant_id="tenant_a",
                        call_id="call_2",
                        tool_name="search_providers",
                        field="cpf",
                        upstream_code="CPF_INVALIDO",
                        attempts=2,
                        created_at=now - timedelta(minutes=3),
                        updated_at=now - timedelta(minutes=1),
                    ),
                    VapiCallCost(
                        call_id="call_1",
                        tenant_id="tenant_a",
                        to_number="+5511999999999",
                        started_at=now - timedelta(minutes=5),
                        ended_at=now - timedelta(minutes=4),
                        duration_seconds=60,
                        assistant_id="asst_1",
                        status="ended",
                        cost_total_usd=1.1,
                        cost_breakdown_json={"total": 1.1},
                        synced_at=now - timedelta(minutes=1),
                    ),
                    VapiCallCost(
                        call_id="call_2",
                        tenant_id="tenant_a",
                        to_number="+5511999999999",
                        started_at=now - timedelta(minutes=4),
                        ended_at=now - timedelta(minutes=3),
                        duration_seconds=60,
                        assistant_id="asst_1",
                        status="ended",
                        cost_total_usd=2.2,
                        cost_breakdown_json={"total": 2.2},
                        synced_at=now - timedelta(minutes=1),
                    ),
                    OpsSyncState(
                        provider="vapi_costs",
                        last_synced_at=now - timedelta(minutes=1),
                        updated_at=now - timedelta(minutes=1),
                    ),
                ]
            )
            session.commit()

            health = get_health(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id="asst_1",
            )
            costs = get_costs(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id="asst_1",
            )
            resilience = get_resilience(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id="asst_1",
            )

        self.assertEqual("warning", health["health_state"])
        self.assertEqual(1, health["counters"]["idempotency_hits"])
        self.assertEqual(1, health["counters"]["repeated_business_errors"])
        self.assertEqual("fresh", health["sync"]["freshness_state"])
        self.assertEqual(120.0, costs["summary"]["total_duration_seconds"])
        self.assertEqual(60.0, costs["summary"]["avg_duration_seconds"])
        self.assertEqual(2, costs["summary"]["calls_with_duration"])
        self.assertTrue(costs["series"][0]["duration_seconds"] > 0)
        self.assertEqual(1, resilience["summary"]["idempotency_hits"])
        self.assertEqual(1, resilience["summary"]["repeated_business_errors"])
        self.assertTrue(resilience["series"]["failed_calls"])
        self.assertFalse(resilience["series"]["technical_failure_events"])
        self.assertTrue(resilience["series"]["idempotency_hits"])
        self.assertTrue(resilience["series"]["repeated_business_errors"])
        self.assertEqual("search_providers", resilience["top_failure_tools"][0]["tool_name"])
        self.assertEqual("search_providers", resilience["business_error_tools"][0]["tool_name"])

    def test_inflight_search_block_is_not_a_wait_for_user_turn(self) -> None:
        sessions = self._session_local()
        with sessions() as session:
            session.add(CallEvent(
                tenant_id='tenant_a', call_id='inflight-call', tool_name='search_providers',
                event_type='provider_search_blocked', error_code='BATCH_DEFERRED',
                payload_masked={'recovery_action': 'wait_current_search'},
                created_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            ))
            session.commit()
            result = get_resilience(session, window='24h', tenant_id='tenant_a', assistant_id=None)
        self.assertEqual(1, result['search_funnel']['blocked_calls'])
        self.assertEqual(0, result['slot_blocks']['waiting_for_new_turn'])

    def test_sixty_day_cost_window_excludes_older_calls(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        with session_local() as session:
            session.add_all(
                [
                    VapiCallCost(
                        call_id="inside_60_days",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(days=45),
                        assistant_id="asst_1",
                        status="ended",
                        cost_total_usd=1.0,
                        cost_breakdown_json={"total": 1.0},
                        synced_at=now,
                    ),
                    VapiCallCost(
                        call_id="outside_60_days",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(days=61),
                        assistant_id="asst_1",
                        status="ended",
                        cost_total_usd=2.0,
                        cost_breakdown_json={"total": 2.0},
                        synced_at=now,
                    ),
                ]
            )
            session.commit()

            try:
                costs = get_costs(
                    session,
                    window="60d",
                    tenant_id="tenant_a",
                    assistant_id="asst_1",
                )
            except ValueError as exc:
                self.fail(f"60d deve ser uma janela valida: {exc}")

        self.assertEqual(1, costs["summary"]["vapi_calls"])
        self.assertEqual(1.0, costs["summary"]["total_cost_usd"])

    def test_overview_counts_terminal_calls_without_classified_events(self) -> None:
        start = datetime(2026, 12, 21, 3, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        started = start + timedelta(minutes=5)

        session_local = self._session_local()
        silence = "silence-timed-out"
        with session_local() as session:
            for call_id, tenant, assistant, call_start, reason in (
                ("normal", "tenant_a", "geral", started, "customer-ended-call"),
                ("failed-handoff", "tenant_a", "geral", started, "assistant-not-found"),
                ("silence", "tenant_a", "geral", started, silence),
                ("in-progress", "tenant_a", "geral", started, None),
                ("other-assistant", "tenant_a", "rede", started, silence),
                ("other-tenant", "tenant_b", "geral", started, silence),
                ("unknown-tenant", None, "geral", started, silence),
                ("outside", "tenant_a", "geral", end, silence),
            ):
                session.add(VapiCallCost(
                    call_id=call_id,
                    tenant_id=tenant,
                    assistant_id=assistant,
                    started_at=call_start,
                    ended_at=call_start + timedelta(minutes=1) if reason else None,
                    raw_call_json={"endedReason": reason},
                ))
            session.add_all([
                CallEvent(
                    tenant_id=tenant,
                    call_id=call_id,
                    tool_name="vapi_call_lifecycle",
                    event_type="vapi_normal_call_completed",
                    final_state="ENCERRADA_USUARIO",
                    ok=True,
                    created_at=started + timedelta(minutes=1),
                )
                for tenant, call_id in (("tenant_a", "normal"), ("tenant_b", "failed-handoff"))
            ])
            session.add(CallEvent(
                tenant_id="tenant_a",
                call_id="other-assistant",
                tool_name="search_providers",
                event_type="tool_completed",
                final_state="EM_ANDAMENTO",
                ok=False,
                created_at=started + timedelta(minutes=1),
            ))
            session.commit()
            kwargs = dict(window="custom", tenant_id="tenant_a", start_at=start, end_at=end)
            general = get_overview(session, assistant_id="geral", **kwargs)
            rede = get_overview(session, assistant_id="rede", **kwargs)
            all_assistants = get_overview(session, assistant_id=None, **kwargs)

        self.assertEqual(3, general["kpis"]["total_calls"])
        self.assertEqual(2, general["kpis"]["automated_resolution_calls"])
        self.assertEqual(1, general["kpis"]["normal_completion_calls"])
        self.assertEqual(1, general["kpis"]["unresolved_calls"])
        self.assertEqual(66.67, general["kpis"]["agent_success_rate_pct"])
        self.assertEqual(3, sum(point["calls"] for point in general["series"]))
        self.assertEqual(2, sum(point["automated_resolutions"] for point in general["series"]))
        self.assertEqual(1, rede["kpis"]["total_calls"])
        self.assertEqual(1, rede["kpis"]["automated_resolution_calls"])
        self.assertEqual(4, all_assistants["kpis"]["total_calls"])
        self.assertEqual(3, all_assistants["kpis"]["automated_resolution_calls"])

    def test_overview_reconciles_assistant_totals_with_events_in_the_window(self) -> None:
        start = datetime(2026, 12, 23, 16, tzinfo=timezone.utc)
        end = start + timedelta(minutes=15)
        session_local = self._session_local()
        with session_local() as session:
            session.add_all([
                CallEvent(
                    tenant_id="tenant_a", call_id=call_id, tool_name="vapi_call_lifecycle",
                    event_type="vapi_normal_call_completed", ok=True,
                    created_at=timestamp,
                )
                for call_id, timestamp in (
                    ("long-call", start),
                    ("long-call", start + timedelta(minutes=2)),
                    ("awaiting-sync", start + timedelta(minutes=1)),
                    ("at-end", end),
                )
            ])
            session.add_all([
                VapiCallCost(
                    tenant_id="tenant_a", call_id="long-call", assistant_id="geral",
                    started_at=start - timedelta(minutes=2), ended_at=start + timedelta(minutes=1),
                ),
                VapiCallCost(
                    tenant_id="tenant_b", call_id="awaiting-sync", assistant_id="rede",
                    started_at=start, ended_at=start + timedelta(minutes=1),
                ),
                VapiCallCost(
                    tenant_id="tenant_a", call_id="at-end", assistant_id="geral",
                    started_at=start - timedelta(minutes=1), ended_at=end,
                ),
            ])
            session.commit()
            kwargs = dict(window="custom", tenant_id="tenant_a", start_at=start, end_at=end)
            operation = get_overview(session, assistant_id=None, **kwargs)
            general = get_overview(session, assistant_id="geral", **kwargs)
            network = get_overview(session, assistant_id="rede", **kwargs)

        self.assertEqual(2, operation["kpis"]["total_calls"])
        self.assertEqual(1, general["kpis"]["total_calls"])
        self.assertEqual(0, network["kpis"]["total_calls"])
        self.assertEqual({
            "items": [{"assistant_id": "geral", "total_calls": 1}],
            "unassigned_calls": 1,
        }, operation["assistant_breakdown"])
        self.assertEqual(
            operation["kpis"]["total_calls"],
            general["kpis"]["total_calls"] + network["kpis"]["total_calls"]
            + operation["assistant_breakdown"]["unassigned_calls"],
        )

    def test_resolved_initial_human_request_is_distinct_from_unanswered_question(self) -> None:
        started = datetime.now(timezone.utc) - timedelta(minutes=5)
        session_local = self._session_local()
        with session_local() as session:
            for call_id, answer, direct_human, reason in (
                ("human-request", "not_applicable", True, "assistant-forwarded-call"),
                ("fallback", "unanswered", False, "assistant-forwarded-call"),
                ("silence", "not_applicable", False, "silence-timed-out"),
                ("answered", "answered", False, "customer-ended-call"),
            ):
                session.add(VapiCallCost(
                    call_id=call_id, tenant_id="tenant_a", assistant_id="geral",
                    started_at=started, ended_at=started + timedelta(minutes=1),
                    raw_call_json={"endedReason": reason, QUESTION_QUALITY_KEY: {
                        "answer_outcome": answer, "initial_human_connected": direct_human,
                    }},
                ))
                if reason != "silence-timed-out":
                    normal = reason == "customer-ended-call"
                    session.add(CallEvent(
                        tenant_id="tenant_a", call_id=call_id, tool_name="vapi_call_lifecycle",
                        ok=True, created_at=started,
                        event_type="vapi_normal_call_completed" if normal else "vapi_native_transfer_completed",
                        final_state="ENCERRADA_USUARIO" if normal else "TRANSFERIDA_HUMANO",
                    ))
            session.commit()
            view = get_overview(session, window="24h", tenant_id="tenant_a", assistant_id="geral")
            other = get_overview(session, window="24h", tenant_id="tenant_b", assistant_id="geral")

        self.assertEqual(4, view["kpis"]["total_calls"])
        self.assertEqual(2, view["kpis"]["automated_resolution_calls"])
        self.assertEqual({
            "enabled": True, "classified_calls": 4, "fully_answered_calls": 1,
            "partly_answered_calls": 0, "unanswered_calls": 1,
            "initial_human_resolutions": 1, "resolved_calls": 3,
        }, view["question_quality"])
        self.assertEqual(0, other["question_quality"]["classified_calls"])

    def test_counts_normal_ends_as_automatic_resolutions(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        def event(
            call_id: str,
            tool_name: str,
            *,
            ok: bool,
            final_state: str,
            error_code: str | None = None,
            minutes_ago: int = 1,
            tenant_id: str = "tenant_a",
            event_type: str = "tool_completed",
        ) -> CallEvent:
            return CallEvent(
                tenant_id=tenant_id,
                call_id=call_id,
                tool_call_id=f"{call_id}-{tool_name}-{minutes_ago}",
                tool_name=tool_name,
                event_type=event_type,
                final_state=final_state,
                ok=ok,
                duration_ms=500,
                error_code=error_code,
                payload_masked={},
                created_at=now - timedelta(minutes=minutes_ago),
            )

        with session_local() as session:
            session.add_all(
                [
                    event("automatic", "search_providers", ok=True, final_state="RESOLVIDA_AUTOMATICO", minutes_ago=8),
                    event("handoff", "search_providers", ok=True, final_state="RESOLVIDA_AUTOMATICO", minutes_ago=7),
                    event("handoff", "handoff_human", ok=True, final_state="TRANSFERIDA_HUMANO", minutes_ago=6),
                    event("validation", "search_providers", ok=False, final_state="TRANSFERIDA_HUMANO", error_code="VALIDATION", minutes_ago=5),
                    event("technical", "search_providers", ok=False, final_state="TRANSFERIDA_HUMANO", error_code="TIMEOUT", minutes_ago=4),
                    event("technical", "handoff_human", ok=True, final_state="TRANSFERIDA_HUMANO", minutes_ago=3),
                    event("handoff", "handoff_human", ok=True, final_state="TRANSFERIDA_HUMANO", tenant_id="tenant_b", minutes_ago=2),
                    event(
                        "normal_customer_end",
                        "vapi_call_lifecycle",
                        ok=True,
                        final_state="ENCERRADA_USUARIO",
                        event_type="vapi_normal_call_completed",
                        minutes_ago=2,
                    ),
                    event(
                        "normal_agent_end",
                        "vapi_call_lifecycle",
                        ok=True,
                        final_state="ENCERRADA_AGENTE",
                        event_type="vapi_normal_call_completed",
                        minutes_ago=1,
                    ),
                ]
            )
            session.commit()

            overview = get_overview(session, window="24h", tenant_id="tenant_a", assistant_id=None)
            tools = get_tools(session, window="24h", tenant_id="tenant_a", assistant_id=None)
            resilience = get_resilience(session, window="24h", tenant_id="tenant_a", assistant_id=None)

        self.assertEqual("v7", overview["metric_version"])
        self.assertEqual(6, overview["kpis"]["total_calls"])
        self.assertEqual(3, overview["kpis"]["automated_resolution_calls"])
        self.assertEqual(2, overview["kpis"]["successful_handoff_calls"])
        self.assertEqual(2, overview["kpis"]["normal_completion_calls"])
        self.assertEqual(5, overview["kpis"]["successful_agent_calls"])
        self.assertEqual(83.33, overview["kpis"]["agent_success_rate_pct"])
        self.assertEqual(5, overview["kpis"]["success_calls"])
        # A handoff succeeds as an agent action but remains unresolved by automation.
        self.assertEqual(3, overview["kpis"]["failed_calls"])
        self.assertEqual(3, overview["kpis"]["unresolved_calls"])
        self.assertEqual(1, overview["kpis"]["technical_failure_events"])
        self.assertEqual(6, overview["kpis"]["tool_execution_count"])
        self.assertEqual(16.67, overview["kpis"]["technical_failure_rate_pct"])
        self.assertEqual(2, sum(point["successful_handoffs"] for point in overview["series"]))
        self.assertEqual(3, sum(point["automated_resolutions"] for point in overview["series"]))
        self.assertEqual(2, sum(point["normal_completions"] for point in overview["series"]))

        tools_by_name = {item["tool_name"]: item for item in tools["items"]}
        self.assertEqual(1, tools_by_name["search_providers"]["technical_failure_events"])
        self.assertEqual(0, tools_by_name["handoff_human"]["technical_failure_events"])
        self.assertEqual(1, resilience["summary"]["technical_failure_events"])
        self.assertTrue(resilience["series"]["technical_failure_events"])

    def test_resilience_v5_search_funnel_uses_distinct_event_time_scoped_calls(self) -> None:
        """A duplicate or late search event must not inflate the v5 call funnel."""
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        def event(
            call_id: str,
            event_type: str,
            *,
            tenant_id: str = "tenant_a",
            error_code: str | None = None,
            payload: dict | None = None,
            minutes_ago: int = 1,
        ) -> CallEvent:
            return CallEvent(
                tenant_id=tenant_id,
                call_id=call_id,
                tool_call_id=None,
                tool_name="search_providers",
                event_type=event_type,
                final_state="EM_ANDAMENTO",
                ok=event_type in {"provider_search_completed", "provider_search_result_reused"},
                duration_ms=None,
                error_code=error_code,
                payload_masked=payload or {},
                created_at=now - timedelta(minutes=minutes_ago),
            )

        with session_local() as session:
            session.add_all(
                [
                    event("search_a", "provider_search_requested", minutes_ago=9),
                    event("search_a", "provider_search_requested", minutes_ago=8),
                    event("search_a", "provider_search_blocked", error_code="SLOT_UNCONFIRMED", payload={"recovery_action": "collect_cpf"}, minutes_ago=7),
                    event("search_a", "provider_search_blocked", error_code="SLOT_UNCONFIRMED", payload={"recovery_action": "collect_cidade"}, minutes_ago=7),
                    event("search_a", "provider_search_blocked", error_code="SLOT_UNCONFIRMED", payload={"recovery_action": "collect_especialidade"}, minutes_ago=7),
                    event("search_a", "provider_search_blocked", error_code="USER_TURN_REQUIRED", payload={"recovery_action": "collect_cpf"}, minutes_ago=7),
                    event("search_a", "provider_search_upstream_started", minutes_ago=6),
                    event("search_a", "provider_search_completed", payload={"provider_count": 2, "cpf": "never-return-this"}, minutes_ago=5),
                    event("search_a", "provider_search_result_reused", payload={"reused_result": True, "provider_count": 2}, minutes_ago=4),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_AUTH", minutes_ago=3),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_AUTH", minutes_ago=2),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_TIMEOUT", minutes_ago=2),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_NETWORK", minutes_ago=2),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_5XX", minutes_ago=2),
                    event("search_a", "provider_search_failed", error_code="UPSTREAM_UNEXPECTED", minutes_ago=2),
                    event("search_a", "provider_handoff_recommended", error_code="UPSTREAM_AUTH", minutes_ago=2),
                    event("search_a", "vapi_native_transfer_completed", minutes_ago=1),
                    event("search_other", "provider_search_requested", minutes_ago=2),
                    event("search_late", "provider_search_requested", minutes_ago=24 * 60 + 1),
                    event("search_future", "provider_search_requested", minutes_ago=-5),
                    event("search_b", "provider_search_requested", tenant_id="tenant_b", minutes_ago=2),
                    VapiCallCost(call_id="search_a", tenant_id="tenant_a", assistant_id="assistant_a", started_at=now - timedelta(minutes=9), synced_at=now),
                    VapiCallCost(call_id="search_other", tenant_id="tenant_a", assistant_id="assistant_b", started_at=now - timedelta(minutes=2), synced_at=now),
                ]
            )
            session.commit()

            resilience = get_resilience(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id="assistant_a",
            )

        self.assertEqual("v7", resilience["metric_version"])
        self.assertEqual(
            {
                "attempted_calls": 1,
                "blocked_calls": 1,
                "upstream_started_calls": 1,
                "completed_calls": 1,
                "provider_result_calls": 1,
                "reused_result_calls": 1,
            },
            resilience["search_funnel"],
        )
        self.assertEqual(
            {"cpf": 1, "city": 1, "specialty": 1, "waiting_for_new_turn": 1},
            resilience["slot_blocks"],
        )
        self.assertEqual(
            {"auth": 1, "timeout": 1, "network": 1, "five_xx": 1, "unexpected": 1},
            resilience["upstream_failures"],
        )
        self.assertEqual(
            {"recommendations": 1, "native_transfers": 1},
            resilience["handoff_flow"],
        )
        self.assertEqual(1, sum(point["value"] for point in resilience["series"]["blocks"]))
        self.assertEqual(1, sum(point["value"] for point in resilience["series"]["successes"]))
        self.assertEqual(1, sum(point["value"] for point in resilience["series"]["external_failures"]))
        self.assertNotIn("never-return-this", str(resilience))

    def test_resilience_global_assistant_filter_keeps_tenant_call_identity(self) -> None:
        """A shared call ID from another tenant must not enter an assistant-scoped funnel."""
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        with session_local() as session:
            session.add_all(
                [
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="shared_call",
                        tool_call_id=None,
                        tool_name="search_providers",
                        event_type="provider_search_requested",
                        final_state="EM_ANDAMENTO",
                        ok=None,
                        duration_ms=None,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=2),
                    ),
                    CallEvent(
                        tenant_id="tenant_b",
                        call_id="shared_call",
                        tool_call_id=None,
                        tool_name="search_providers",
                        event_type="provider_search_requested",
                        final_state="EM_ANDAMENTO",
                        ok=None,
                        duration_ms=None,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=2),
                    ),
                    VapiCallCost(
                        call_id="shared_call",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=2),
                        synced_at=now,
                    ),
                ]
            )
            session.commit()

            resilience = get_resilience(
                session,
                window="24h",
                tenant_id=None,
                assistant_id="assistant_a",
            )

        self.assertEqual(1, resilience["search_funnel"]["attempted_calls"])

    def test_resilience_voice_quality_metrics_are_null_safe_and_tenant_assistant_scoped(self) -> None:
        """Removing cost-table scope filters must not leak another tenant's quality metrics."""
        session_local = self._session_local()
        now = datetime.now(timezone.utc)
        # Anchor both metric rows in the middle of an hour bucket. Seeding at
        # `now - Nmin` lets an hour boundary fall between the rows once per
        # hour, splitting the average series into [400.0, 600.0] (sum 1000.0)
        # instead of [500.0].
        bucket_anchor = (now - timedelta(hours=1)).replace(minute=30, second=0, microsecond=0)
        with session_local() as session:
            session.add_all(
                [
                    VapiCallCost(
                        call_id="quality-a-one",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=bucket_anchor - timedelta(minutes=8),
                        turn_latency_average_ms=400.0,
                        assistant_interruptions=0,
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="quality-a-two",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=bucket_anchor - timedelta(minutes=7),
                        turn_latency_average_ms=600.0,
                        assistant_interruptions=2,
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="quality-a-legacy",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=6),
                        turn_latency_average_ms=None,
                        assistant_interruptions=None,
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="quality-other-assistant",
                        tenant_id="tenant_a",
                        assistant_id="assistant_b",
                        started_at=now - timedelta(minutes=5),
                        turn_latency_average_ms=900.0,
                        assistant_interruptions=9,
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="quality-other-tenant",
                        tenant_id="tenant_b",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=5),
                        turn_latency_average_ms=900.0,
                        assistant_interruptions=9,
                        synced_at=now,
                        is_verified=True,
                    ),
                ]
            )
            session.commit()

            resilience = get_resilience(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id="assistant_a",
            )

        self.assertEqual(2, resilience["voice_quality"]["calls_with_metrics"])
        self.assertEqual(500.0, resilience["voice_quality"]["average_turn_latency_ms"])
        self.assertEqual(2, resilience["voice_quality"]["total_assistant_interruptions"])
        self.assertEqual(1, resilience["voice_quality"]["calls_with_assistant_interruptions"])
        self.assertEqual(
            [500.0],
            [point["value"] for point in resilience["series"]["turn_latency_average_ms"]],
        )
        self.assertEqual(2, sum(point["value"] for point in resilience["series"]["assistant_interruptions"]))

    def test_operational_report_is_a_pdf_for_the_requested_tenant(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)

        with session_local() as session:
            session.add(
                CallEvent(
                    tenant_id="tenant_a",
                    call_id="call_report",
                    tool_call_id="tc_report",
                    tool_name="search_providers",
                    event_type="tool_completed",
                    final_state="RESOLVIDA_AUTOMATICO",
                    ok=True,
                    duration_ms=900,
                    error_code=None,
                    payload_masked={},
                    created_at=now - timedelta(days=2),
                )
            )
            session.commit()

            report_pdf = build_operational_report_pdf(
                session,
                period_days=15,
                tenant_id="tenant_a",
                assistant_id=None,
            )

        self.assertTrue(report_pdf.startswith(b"%PDF-"))
        self.assertGreater(len(report_pdf), 1_000)

    def test_cost_window_uses_started_at_and_preserves_null_vs_zero(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)
        with session_local() as session:
            session.add_all(
                [
                    VapiCallCost(
                        call_id="missing",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(minutes=10),
                        cost_total_usd=None,
                        synced_at=now - timedelta(days=20),
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="zero",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(minutes=9),
                        cost_total_usd=Decimal("0"),
                        cost_total_brl=Decimal("0"),
                        synced_at=now - timedelta(days=20),
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="old-call-synced-now",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(days=2),
                        cost_total_usd=Decimal("99"),
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="other-tenant",
                        tenant_id="tenant_b",
                        started_at=now - timedelta(minutes=8),
                        cost_total_usd=Decimal("50"),
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="quarantine",
                        tenant_id=None,
                        started_at=now - timedelta(minutes=7),
                        cost_total_usd=Decimal("50"),
                        synced_at=now,
                        is_verified=True,
                    ),
                    VapiCallCost(
                        call_id="legacy-unverified",
                        tenant_id="tenant_a",
                        started_at=now - timedelta(minutes=6),
                        cost_total_usd=Decimal("50"),
                        synced_at=now,
                        is_verified=False,
                    ),
                ]
            )
            session.commit()
            costs = get_costs(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id=None,
            )

        self.assertEqual(2, costs["summary"]["vapi_calls"])
        self.assertEqual(1, costs["summary"]["calls_with_cost"])
        self.assertEqual(1, costs["summary"]["calls_without_cost"])
        self.assertEqual(50.0, costs["summary"]["coverage_pct"])
        self.assertEqual(0.0, costs["summary"]["total_cost_usd"])

    def test_ptax_conversion_and_tool_metrics_remain_separate(self) -> None:
        session_local = self._session_local()
        now = datetime.now(timezone.utc)
        call_date = now.astimezone(ZoneInfo("America/Sao_Paulo")).date()
        with session_local() as session:
            session.add(
                ExchangeRate(
                    rate_date=call_date,
                    base_currency="USD",
                    quote_currency="BRL",
                    sale_rate=Decimal("5.12345678"),
                    source="BCB_PTAX",
                    is_provisional=False,
                )
            )
            session.add(
                VapiCallCost(
                    call_id="financial-call",
                    tenant_id="tenant_a",
                    started_at=now - timedelta(minutes=10),
                    cost_total_usd=Decimal("1.20000000"),
                    cost_total_brl=Decimal("6.14814814"),
                    usd_brl_rate=Decimal("5.12345678"),
                    fx_rate_date=call_date,
                    cost_transport_usd=Decimal("0.2"),
                    cost_llm_usd=Decimal("0.8"),
                    cost_other_usd=Decimal("0.2"),
                    synced_at=now,
                    is_verified=True,
                )
            )
            session.add(
                CallEvent(
                    tenant_id="tenant_a",
                    call_id="financial-call",
                    tool_call_id="tc_financial",
                    tool_name="search_providers",
                    event_type="tool_completed",
                    final_state="RESOLVIDA_AUTOMATICO",
                    ok=True,
                    duration_ms=900,
                    error_code=None,
                    payload_masked={},
                    created_at=now - timedelta(minutes=9),
                )
            )
            session.commit()
            costs = get_costs(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id=None,
            )
            tools = get_tools(
                session,
                window="24h",
                tenant_id="tenant_a",
                assistant_id=None,
            )

        self.assertEqual(6.15, costs["summary"]["total_cost_brl"])
        self.assertEqual(1, costs["reconciliation"]["component_adjustment_calls"])
        self.assertEqual(100.0, costs["reconciliation"]["linkage_coverage_pct"])
        self.assertNotIn("total_cost_usd", tools["items"][0])
        self.assertNotIn("avg_cost_per_call_usd", tools["items"][0])


if __name__ == "__main__":
    unittest.main()
