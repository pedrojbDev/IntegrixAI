import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.core.security.ops import hash_password
from app.db import Base, get_db
from app.main import app
from app.models.ops_auth import OpsUser, OpsUserTenant
from tests.local_client import LocalASGIClient


def production_settings(**overrides):
    values = {
        "_env_file": None,
        "environment": "production",
        "database_url": "postgresql+psycopg://app:secret@db.prod.internal:5432/integrix",
        "db_enabled": True,
        "data_mode": "external_api",
        "tenant_map": {"+5511999999999": "tenant_a"},
        "webhook_secret": "secret",
        "ops_dashboard_token": "ops-bootstrap-token",
        "audit_write_mode": "async",
        "external_api_base_url": "https://api.customer-prod.internal",
        "external_api_auth_type": "basic",
        "external_api_username": "user",
        "external_api_password": "password",
    }
    values.update(overrides)
    return Settings(**values)


class DashboardRouteTests(unittest.TestCase):
    def test_custom_dashboard_range_requires_valid_dates(self) -> None:
        client = self._client()
        self._bootstrap(client)
        valid = client.get(
            "/ops/dashboard/overview?window=custom&tenant_id=tenant_a&start_date=2026-01-10&end_date=2026-01-12"
        )
        self.assertEqual(200, valid.status_code)
        for query in (
            "window=custom",
            "window=custom&start_date=2026-01-12&end_date=2026-01-10",
            "window=custom&start_date=2025-01-01&end_date=2026-12-31",
        ):
            with self.subTest(query=query):
                response = client.get(f"/ops/dashboard/overview?tenant_id=tenant_a&{query}")
                self.assertEqual(422, response.status_code)

    def test_custom_dates_are_inclusive_in_sao_paulo_and_scope_audit(self) -> None:
        from datetime import datetime, timezone

        from app.models.call_event import CallEvent

        with self.session_local() as session:
            for tenant, call_id, created_at in (
                ("tenant_a", "at_start", datetime(2026, 1, 10, 3, tzinfo=timezone.utc)),
                ("tenant_a", "at_end", datetime(2026, 1, 13, 3, tzinfo=timezone.utc)),
                ("tenant_b", "other", datetime(2026, 1, 10, 3, tzinfo=timezone.utc)),
            ):
                session.add(CallEvent(
                    tenant_id=tenant, call_id=call_id, tool_call_id=call_id,
                    tool_name="search_providers", event_type="tool_completed",
                    final_state="RESOLVIDA_AUTOMATICO", ok=True, created_at=created_at,
                ))
            session.commit()
        client = self._client()
        self._bootstrap(client)
        dates = "tenant_id=tenant_a&start_date=2026-01-10&end_date=2026-01-12"
        overview = client.get(f"/ops/dashboard/overview?window=custom&{dates}")
        summary = client.get(f"/ops/audit/summary?{dates}")
        recent = client.get(f"/ops/audit/recent?{dates}")
        self.assertEqual(200, overview.status_code)
        self.assertEqual(1, overview.json()["kpis"]["total_calls"])
        self.assertEqual(1, summary.json()["totals"]["total_calls"])
        self.assertEqual(["at_start"], [item["call_id"] for item in recent.json()["items"]])

    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.session_local = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
        self.route_session_patch = patch("app.api.routes.ops.SessionLocal", self.session_local)
        self.route_session_patch.start()

    def tearDown(self) -> None:
        self.route_session_patch.stop()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def _client(self, settings: Settings | None = None) -> LocalASGIClient:
        selected_settings = settings or production_settings()
        app.dependency_overrides[get_settings] = lambda: selected_settings

        def override_db():
            session = self.session_local()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_db
        return LocalASGIClient(app, base_url="https://testserver")

    def _patch_spa_dist(self):
        temp_dir = tempfile.TemporaryDirectory()
        root = Path(temp_dir.name)
        assets = root / "assets"
        assets.mkdir()
        (root / "index.html").write_text(
            '<div id="root"></div><script type="module" src="/dashboard/assets/index.js"></script>',
            encoding="utf-8",
        )
        (assets / "index.js").write_text("console.log('spa')", encoding="utf-8")
        return temp_dir, patch("app.api.routes.dashboard._SPA_INDEX_PATH", root / "index.html"), patch(
            "app.api.routes.dashboard._SPA_ASSETS_PATH",
            assets,
        )

    def _bootstrap(self, client: LocalASGIClient, email: str = "admin@example.com") -> dict:
        response = client.post(
            "/ops/bootstrap",
            json={
                "email": email,
                "password": "long-initial-password",
                "token": "ops-bootstrap-token",
            },
        )
        self.assertEqual(201, response.status_code, response.text)
        return response.json()

    @staticmethod
    def _csrf(client: LocalASGIClient) -> dict[str, str]:
        return {
            "x-csrf-token": client.cookies.get("integrix_ops_csrf"),
            "origin": "https://testserver",
        }

    def _create_tenant_user(
        self,
        *,
        email: str = "client@example.com",
        tenants: tuple[str, ...] = ("tenant_a",),
        password: str = "client-password-123",
        must_change_password: bool = False,
    ) -> None:
        with self.session_local() as session:
            user = OpsUser(
                email=email,
                password_hash=hash_password(password),
                role="tenant_user",
                is_active=True,
                must_change_password=must_change_password,
            )
            session.add(user)
            session.flush()
            session.add_all(
                OpsUserTenant(user_id=user.id, tenant_id=tenant_id)
                for tenant_id in tenants
            )
            session.commit()

    def test_dashboard_serves_spa_without_accepting_token_query_or_header(self) -> None:
        client = self._client()
        temp_dir, index_patch, assets_patch = self._patch_spa_dist()
        with temp_dir, index_patch, assets_patch:
            response = client.get(
                "/dashboard?token=ops-bootstrap-token",
                headers={"x-ops-token": "ops-bootstrap-token"},
            )

        self.assertEqual(200, response.status_code)
        self.assertIn("/dashboard/assets/index.js", response.text)
        self.assertNotIn("integrix_ops_session", response.headers.get("set-cookie", ""))

    def test_dashboard_assets_and_client_routes_use_spa(self) -> None:
        client = self._client()
        temp_dir, index_patch, assets_patch = self._patch_spa_dist()
        with temp_dir, index_patch, assets_patch:
            asset = client.get("/dashboard/assets/index.js")
            diagnostics = client.get("/dashboard/diagnostics")
            users = client.get("/dashboard/admin/users")

        self.assertEqual(200, asset.status_code)
        self.assertEqual(200, diagnostics.status_code)
        self.assertEqual(200, users.status_code)

    def test_bootstrap_is_single_use_and_token_never_authenticates_dashboard(self) -> None:
        client = self._client()
        principal = self._bootstrap(client)["principal"]

        duplicate = client.post(
            "/ops/bootstrap",
            json={
                "email": "other@example.com",
                "password": "long-initial-password",
                "token": "ops-bootstrap-token",
            },
        )
        client.cookies.clear()
        token_only = client.get(
            "/ops/session",
            headers={"x-ops-token": "ops-bootstrap-token"},
        )

        self.assertEqual("platform_admin", principal["role"])
        self.assertFalse(principal["must_change_password"])
        self.assertEqual(409, duplicate.status_code)
        self.assertEqual(401, token_only.status_code)

    def test_email_password_session_and_csrf_logout(self) -> None:
        client = self._client()
        self._bootstrap(client)
        client.cookies.clear()

        login = client.post(
            "/ops/session",
            json={"email": "ADMIN@example.com", "password": "long-initial-password"},
        )
        session = client.get("/ops/session")
        rejected_logout = client.delete("/ops/session")
        logout = client.delete("/ops/session", headers=self._csrf(client))
        revoked = client.get("/ops/session")

        self.assertEqual(200, login.status_code)
        self.assertEqual("admin@example.com", session.json()["principal"]["email"])
        self.assertIn("HttpOnly", login.headers.get("set-cookie", ""))
        self.assertIn("Secure", login.headers.get("set-cookie", ""))
        self.assertEqual(403, rejected_logout.status_code)
        self.assertEqual(204, logout.status_code)
        self.assertEqual(401, revoked.status_code)

    def test_login_rate_limit_is_persisted_in_database(self) -> None:
        client = self._client(production_settings(ops_login_max_attempts=3))
        self._bootstrap(client)
        client.cookies.clear()

        first = client.post(
            "/ops/session",
            json={"email": "admin@example.com", "password": "incorrect-password"},
        )
        second = client.post(
            "/ops/session",
            json={"email": "admin@example.com", "password": "incorrect-password"},
        )
        third = client.post(
            "/ops/session",
            json={"email": "admin@example.com", "password": "incorrect-password"},
        )
        blocked = client.post(
            "/ops/session",
            json={"email": "admin@example.com", "password": "long-initial-password"},
        )

        self.assertEqual(401, first.status_code)
        self.assertEqual(401, second.status_code)
        self.assertEqual(401, third.status_code)
        self.assertEqual(429, blocked.status_code)

    def test_tenant_user_is_closed_to_memberships_and_cross_tenant_access(self) -> None:
        self._create_tenant_user(tenants=("tenant_a", "tenant_b"))
        client = self._client()
        login = client.post(
            "/ops/session",
            json={"email": "client@example.com", "password": "client-password-123"},
        )
        with patch("app.api.routes.ops.get_overview", return_value={"tenant_id": "tenant_b"}):
            allowed = client.get("/ops/dashboard/overview?tenant_id=tenant_b")
            missing = client.get("/ops/dashboard/overview")
            denied = client.get("/ops/dashboard/overview?tenant_id=tenant_c")
        sync = client.post("/ops/costs/sync", headers=self._csrf(client))

        self.assertEqual(200, login.status_code)
        self.assertEqual(200, allowed.status_code)
        self.assertEqual(400, missing.status_code)
        self.assertEqual(403, denied.status_code)
        self.assertEqual(403, sync.status_code)

    def test_single_tenant_user_gets_membership_when_filter_is_absent(self) -> None:
        self._create_tenant_user()
        client = self._client()
        client.post(
            "/ops/session",
            json={"email": "client@example.com", "password": "client-password-123"},
        )
        with patch("app.api.routes.ops.get_health", return_value={"health_state": "stable"}) as service:
            response = client.get("/ops/dashboard/health")

        self.assertEqual(200, response.status_code)
        self.assertEqual("tenant_a", service.call_args.kwargs["tenant_id"])

    def test_tenant_selector_lists_only_authorized_organizations_and_global_access(self) -> None:
        from app.models.tenant import TenantRecord

        with self.session_local() as session:
            session.add_all([
                TenantRecord(id="tenant_a", display_name="Plano Brasil Saúde", implementation_key="pbsaude"),
                TenantRecord(id="tenant_b", display_name="Outra organização", implementation_key="pbsaude"),
            ])
            session.commit()
        settings = production_settings(tenant_assistant_map={"configured-assistant": "configured-tenant"})
        client = self._client(settings)
        route = "/ops/dashboard/tenants"
        self.assertEqual(401, client.get(route).status_code)
        self._bootstrap(client)
        admin_options = client.get(route).json()
        self.assertFalse(admin_options["global_allowed"])
        self.assertEqual({"tenant_a", "tenant_b", "configured-tenant"}, {item["id"] for item in admin_options["items"]})

        app.dependency_overrides[get_settings] = lambda: settings.model_copy(update={"ops_allow_global_queries": True})
        self.assertTrue(client.get(route).json()["global_allowed"])

        self._create_tenant_user(tenants=("tenant_a", "legacy-tenant"))
        client.cookies.clear()
        client.post("/ops/session", json={"email": "client@example.com", "password": "client-password-123"})
        self.assertEqual({
            "global_allowed": False,
            "items": [
                {"id": "legacy-tenant", "name": "legacy-tenant"},
                {"id": "tenant_a", "name": "Plano Brasil Saúde"},
            ],
        }, client.get(route).json())

    def test_tenant_selector_hides_pbsaude_typo_only_in_canonical_scope(self) -> None:
        from app.models.tenant import TenantRecord

        with self.session_local() as session:
            session.add(TenantRecord(id="pbsaude", display_name="PB Saúde", implementation_key="pbsaude"))
            session.commit()
        client = self._client(production_settings(tenant_phone_number_map={"phone-id": "pbasude"}))
        route = "/ops/dashboard/tenants"
        self._bootstrap(client)
        self.assertEqual([
            {"id": "pbsaude", "name": "PB Saúde"},
            {"id": "tenant_a", "name": "tenant_a"},
        ], client.get(route).json()["items"])

        with self.session_local() as session:
            session.add(TenantRecord(id="pbasude", display_name="PB Saúde antiga", implementation_key="pbsaude"))
            session.commit()
        self.assertNotIn("pbasude", [item["id"] for item in client.get(route).json()["items"]])

        self._create_tenant_user(tenants=("pbasude",))
        client.cookies.clear()
        client.post("/ops/session", json={"email": "client@example.com", "password": "client-password-123"})
        self.assertEqual([{"id": "pbasude", "name": "PB Saúde antiga"}], client.get(route).json()["items"])

    def test_assistant_selector_combines_mapped_and_observed_assistants_in_scope(self) -> None:
        from datetime import datetime, timezone

        import httpx

        from app.models.call_event import CallEvent
        from app.models.vapi_call_cost import VapiCallCost

        now = datetime.now(timezone.utc)
        with self.session_local() as session:
            for tenant_id, assistant_id, historical_name in (
                ("tenant_a", "observed-a", "Nome anterior"),
                ("tenant_a", "archived-a", "Atendimento Antigo"),
                ("tenant_b", "foreign-b", "Histórico privado"),
                (None, "unresolved", "Em quarentena"),
            ):
                session.add(VapiCallCost(
                    call_id=assistant_id, tenant_id=tenant_id, assistant_id=assistant_id,
                    started_at=now, raw_call_json={"assistant": {"name": historical_name}},
                ))
                if tenant_id is not None:
                    session.add(CallEvent(
                        tenant_id=tenant_id, call_id=assistant_id, tool_call_id=assistant_id,
                        tool_name="search_providers", event_type="tool_completed", ok=True,
                        final_state="RESOLVIDA_AUTOMATICO", created_at=now,
                    ))
            session.commit()

        client = self._client(production_settings(
            tenant_assistant_map={"mapped-a": "tenant_a", "mapped-b": "tenant_b"},
            vapi_api_key="vapi-test-key",
        ))
        route = "/ops/dashboard/assistants"
        self.assertEqual(401, client.get(route).status_code)
        self._create_tenant_user()
        client.post("/ops/session", json={"email": "client@example.com", "password": "client-password-123"})
        directory = [
            {"id": "mapped-a", "name": "Atendimento Geral", "private_config": "never returned"},
            {"id": "observed-a", "name": "Rede Credenciada"},
            {"id": "mapped-b", "name": "Outro tenant"},
            {"id": "foreign-b", "name": "Também privado"},
            {"id": "unmapped-no-history", "name": "Sem vínculo"},
            {"id": "unresolved", "name": "Em quarentena"},
        ]
        async def get_vapi_assistant(path):
            assistant_id = path.removeprefix("assistant/")
            item = next((entry for entry in directory if entry["id"] == assistant_id), None)
            return httpx.Response(200 if item else 404, json=item, request=httpx.Request("GET", f"https://api.vapi.ai/{path}"))

        with patch("app.core.ops.assistant_catalog.httpx.AsyncClient.get", side_effect=get_vapi_assistant) as directory_request:
            self.assertEqual(403, client.get(f"{route}?tenant_id=tenant_b").status_code)
            directory_request.assert_not_called()
            response = client.get(route)
            self.assertEqual(200, response.status_code)
            self.assertEqual({"items": [
                {"id": "archived-a", "name": "Atendimento Antigo"},
                {"id": "mapped-a", "name": "Atendimento Geral"},
                {"id": "observed-a", "name": "Rede Credenciada"},
            ]}, response.json())
            self.assertEqual({"assistant/archived-a", "assistant/mapped-a", "assistant/observed-a"}, {
                request.args[0] for request in directory_request.call_args_list
            })

        with patch("app.core.ops.assistant_catalog.httpx.AsyncClient.get", side_effect=httpx.ConnectError("unavailable")):
            fallback = client.get(route)
        self.assertEqual(200, fallback.status_code)
        self.assertEqual("Nome anterior", next(
            item["name"] for item in fallback.json()["items"] if item["id"] == "observed-a"
        ))
        overview = "/ops/dashboard/overview"
        self.assertEqual(2, client.get(overview).json()["kpis"]["total_calls"])
        self.assertEqual(1, client.get(f"{overview}?assistant_id=observed-a").json()["kpis"]["total_calls"])

    def test_admin_global_scope_requires_explicit_flag(self) -> None:
        client = self._client()
        self._bootstrap(client)
        required = client.get("/ops/dashboard/overview")
        self.assertEqual(400, required.status_code)
        self.assertEqual(400, client.get("/ops/dashboard/assistants").status_code)

        app.dependency_overrides[get_settings] = lambda: production_settings(
            ops_allow_global_queries=True
        )
        with patch("app.api.routes.ops.get_overview", return_value={"global": True}):
            allowed = client.get("/ops/dashboard/overview")
        self.assertEqual(200, allowed.status_code)
        self.assertEqual(200, client.get("/ops/dashboard/assistants").status_code)

    def test_dashboard_endpoints_accept_extended_windows(self) -> None:
        for endpoint in ("overview", "costs", "tools", "health", "resilience"):
            route = next(
                route
                for route in app.routes
                if getattr(route, "path", None) == f"/ops/dashboard/{endpoint}"
            )
            window_param = next(
                param for param in route.dependant.query_params if param.name == "window"
            )
            for window in ("30d", "60d", "90d"):
                with self.subTest(endpoint=endpoint, window=window):
                    value, errors = window_param.validate(
                        window,
                        {},
                        loc=("query", "window"),
                    )

                    self.assertFalse(errors)
                    self.assertEqual(window, value)

    def test_resilience_route_returns_v5_search_diagnostics_for_authorized_scope(self) -> None:
        client = self._client()
        self._bootstrap(client)
        payload = {
            "metric_version": "v5",
            "tenant_id": "tenant_a",
            "assistant_id": "assistant_a",
            "search_funnel": {"attempted_calls": 4, "blocked_calls": 1, "upstream_started_calls": 3, "completed_calls": 2, "provider_result_calls": 2, "reused_result_calls": 1},
            "slot_blocks": {"cpf": 1, "city": 0, "specialty": 0, "waiting_for_new_turn": 0},
            "upstream_failures": {"auth": 1, "timeout": 0, "network": 0, "five_xx": 0, "unexpected": 0},
            "handoff_flow": {"recommendations": 1, "native_transfers": 1},
            "series": {"blocks": [], "successes": [], "external_failures": []},
        }

        with patch("app.api.routes.ops.get_resilience", return_value=payload) as service:
            response = client.get("/ops/dashboard/resilience?tenant_id=tenant_a&assistant_id=assistant_a")

        self.assertEqual(200, response.status_code)
        self.assertEqual("v5", response.json()["metric_version"])
        self.assertEqual(4, response.json()["search_funnel"]["attempted_calls"])
        self.assertEqual(1, response.json()["upstream_failures"]["auth"])
        self.assertEqual("tenant_a", service.call_args.kwargs["tenant_id"])
        self.assertEqual("assistant_a", service.call_args.kwargs["assistant_id"])

    def test_audit_summary_accepts_extended_dashboard_windows(self) -> None:
        route = next(
            route
            for route in app.routes
            if getattr(route, "path", None) == "/ops/audit/summary"
        )
        since_minutes_param = next(
            param for param in route.dependant.query_params if param.name == "since_minutes"
        )

        for since_minutes in (43200, 86400, 129600):
            with self.subTest(since_minutes=since_minutes):
                value, errors = since_minutes_param.validate(
                    since_minutes,
                    {},
                    loc=("query", "since_minutes"),
                )

                self.assertFalse(errors)
                self.assertEqual(since_minutes, value)

    def test_audit_summary_returns_200_and_isolates_tenants(self) -> None:
        from datetime import datetime, timedelta, timezone

        from app.models.call_event import CallEvent
        from app.models.vapi_call_cost import VapiCallCost

        now = datetime.now(timezone.utc)
        with self.session_local() as session:
            session.add_all(
                [
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="call_shared",
                        tool_call_id="tc_a1",
                        tool_name="search_providers",
                        event_type="tool_completed",
                        final_state="RESOLVIDA_AUTOMATICO",
                        ok=True,
                        duration_ms=1000,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=5),
                    ),
                    CallEvent(
                        tenant_id="tenant_b",
                        call_id="call_shared",
                        tool_call_id="tc_b1",
                        tool_name="search_providers",
                        event_type="tool_completed",
                        final_state="RESOLVIDA_AUTOMATICO",
                        ok=True,
                        duration_ms=1000,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=5),
                    ),
                    VapiCallCost(
                        call_id="call_shared_a",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=5),
                        synced_at=now,
                    ),
                    VapiCallCost(
                        call_id="call_shared",
                        tenant_id="tenant_b",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=5),
                        synced_at=now,
                    ),
                    CallEvent(
                        tenant_id="tenant_a",
                        call_id="call_a_pos",
                        tool_call_id="tc_a_pos",
                        tool_name="search_providers",
                        event_type="tool_completed",
                        final_state="RESOLVIDA_AUTOMATICO",
                        ok=True,
                        duration_ms=1200,
                        error_code=None,
                        payload_masked={},
                        created_at=now - timedelta(minutes=4),
                    ),
                    VapiCallCost(
                        call_id="call_a_pos",
                        tenant_id="tenant_a",
                        assistant_id="assistant_a",
                        started_at=now - timedelta(minutes=4),
                        synced_at=now,
                    ),
                ]
            )
            session.commit()

        client = self._client()
        self._bootstrap(client)

        scoped = client.get("/ops/audit/summary?tenant_id=tenant_a&since_minutes=60")
        self.assertEqual(200, scoped.status_code, scoped.text)
        self.assertEqual(2, scoped.json()["totals"]["total_calls"])

        filtered = client.get(
            "/ops/audit/summary?tenant_id=tenant_a&assistant_id=assistant_a&since_minutes=60"
        )
        self.assertEqual(200, filtered.status_code, filtered.text)
        self.assertEqual(1, filtered.json()["totals"]["total_calls"])

        app.dependency_overrides[get_settings] = lambda: production_settings(
            ops_allow_global_queries=True
        )
        global_filtered = client.get(
            "/ops/audit/summary?assistant_id=assistant_a&since_minutes=60"
        )
        self.assertEqual(200, global_filtered.status_code, global_filtered.text)
        self.assertEqual(2, global_filtered.json()["totals"]["total_calls"])

    def test_admin_crud_returns_temporary_password_once(self) -> None:
        client = self._client()
        self._bootstrap(client)

        created = client.post(
            "/ops/admin/users",
            headers=self._csrf(client),
            json={
                "email": "customer@example.com",
                "role": "tenant_user",
                "tenant_ids": ["tenant_a", "tenant_b"],
            },
        )
        users = client.get("/ops/admin/users")
        user_id = created.json()["user"]["id"]
        reset = client.post(
            f"/ops/admin/users/{user_id}/reset-password",
            headers=self._csrf(client),
        )

        self.assertEqual(201, created.status_code, created.text)
        self.assertTrue(created.json()["temporary_password"])
        self.assertEqual(2, len(users.json()))
        self.assertTrue(reset.json()["temporary_password"])
        self.assertNotEqual(
            created.json()["temporary_password"],
            reset.json()["temporary_password"],
        )

    def test_temporary_password_must_be_changed_and_revokes_session(self) -> None:
        self._create_tenant_user(must_change_password=True)
        client = self._client()
        client.post(
            "/ops/session",
            json={"email": "client@example.com", "password": "client-password-123"},
        )

        dashboard = client.get("/ops/dashboard/overview?tenant_id=tenant_a")
        changed = client.post(
            "/ops/session/password",
            headers=self._csrf(client),
            json={
                "current_password": "client-password-123",
                "new_password": "new-client-password-456",
            },
        )
        revoked = client.get("/ops/session")

        self.assertEqual(403, dashboard.status_code)
        self.assertEqual(204, changed.status_code)
        self.assertEqual(401, revoked.status_code)

    def test_report_is_tenant_scoped_and_audited(self) -> None:
        client = self._client()
        self._bootstrap(client)
        with patch(
            "app.api.routes.ops.build_operational_report_pdf",
            return_value=b"%PDF-demo",
        ) as report:
            response = client.get(
                "/ops/reports/operational.pdf?period_days=30&tenant_id=tenant_a"
            )

        self.assertEqual(200, response.status_code)
        self.assertEqual("application/pdf", response.headers.get("content-type"))
        self.assertEqual("tenant_a", report.call_args.kwargs["tenant_id"])


if __name__ == "__main__":
    unittest.main()
