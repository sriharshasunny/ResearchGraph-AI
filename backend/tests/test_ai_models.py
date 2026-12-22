from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from google import genai

from backend import ai_models, main, pipeline
from backend.auth import AuthenticatedCaller


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("GEMINI_TEXT_MODELS", "verified-primary,verified-alternative")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-canary")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("RAG_AI_MAX_RETRIES", "1")
    for var in ("GEMINI_TEXT_RPM", "GEMINI_EMBED_RPM", "GEMINI_EMBED_TPM"):
        monkeypatch.setenv(var, "0")


@pytest.mark.parametrize(
    "failures,retry_after,budget,expected_sleeps,expected_timeout_ms",
    [
        (3, None, 120, [2.5, 5.0, 10.0], [20000, 20000, 20000, 20000]),
        (4, None, 120, [2.5, 5.0, 10.0], [20000, 20000, 20000, 20000]),
        (1, "30", 40, [30.0], [20000, 10000]),
        (1, "30", 25, [], [20000]),
    ],
)
def test_gemini_503_retry_policy(monkeypatch, configured, failures, retry_after, budget, expected_sleeps, expected_timeout_ms):
    monkeypatch.delenv("RAG_AI_MAX_RETRIES")
    monkeypatch.setenv("GEMINI_MAX_RETRY_SECONDS", str(budget))
    sleeps = []
    timeouts = []
    clock = 100.0

    def sleep(delay):
        nonlocal clock
        sleeps.append(delay)
        clock += delay

    class Client:
        def __init__(self, *, api_key, http_options):
            timeouts.append(http_options.timeout)
            self.models = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def generate_content(self, **kwargs):
            if len(timeouts) <= failures:
                headers = {"Retry-After": retry_after} if retry_after else {}
                raise genai.errors.ServerError(
                    503, {"error": {"code": 503, "status": "UNAVAILABLE"}}, SimpleNamespace(headers=headers)
                )
            return SimpleNamespace(text="recovered")

    monkeypatch.setattr(pipeline, "time", SimpleNamespace(monotonic=lambda: clock))
    monkeypatch.setattr(pipeline.random, "uniform", lambda _low, high: high)
    monkeypatch.setattr(genai, "Client", Client)
    provider = pipeline.GeminiProvider()
    messages = [{"role": "user", "content": "test"}]
    if failures >= len(expected_timeout_ms):
        with pytest.raises(pipeline.AIProviderRequestError) as error:
            provider.complete(messages, timeout=20, sleep_fn=sleep)
        assert error.value.status_code == 503
        assert error.value.error_type == "UNAVAILABLE"
        assert error.value.category == "provider_unavailable"
    else:
        assert provider.complete(messages, timeout=20, sleep_fn=sleep) == "recovered"
    assert sleeps == expected_sleeps
    assert timeouts == expected_timeout_ms


def test_settings_auth_validation_and_owner_isolation(monkeypatch, configured):
    client = TestClient(main.app)
    assert client.get("/api/ai/settings").status_code == 401
    assert client.put("/api/ai/settings", json={}).status_code == 401
    assert client.get("/api/ai/health").status_code == 401
    alice = AuthenticatedCaller("00000000-0000-0000-0000-000000000001", "alice-test-token")
    bob = AuthenticatedCaller("00000000-0000-0000-0000-000000000002", "bob-test-token")
    caller = alice
    monkeypatch.setenv("SUPABASE_URL", "https://example.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-publishable")
    rows = {alice.access_token: {}, bob.access_token: {}}

    def auth_request(method, url, *, headers, json, **kwargs):
        assert url == "https://example.invalid/auth/v1/user"
        token = headers["Authorization"].removeprefix("Bearer ")
        if method == "PUT":
            rows[token].update(json["data"])
        owner = alice if token == alice.access_token else bob
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                               json=lambda: {"id": owner.user_id, "user_metadata": rows[token]})

    monkeypatch.setattr(ai_models.requests, "request", auth_request)
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller
    try:
        invalid = client.put("/api/ai/settings", json={"model": "arbitrary", "fallback": True})
        assert invalid.status_code == 422
        assert client.put("/api/ai/settings", json={"owner_id": bob.user_id}).status_code == 422
        saved = client.put("/api/ai/settings", json={"model": "verified-alternative", "fallback": False})
        assert saved.status_code == 200
        assert saved.headers["Cache-Control"] == "private, no-store"
        assert saved.json()["preference"] == {"model": "verified-alternative", "fallback": False}
        assert "secret-canary" not in saved.text and "alice-test-token" not in saved.text
        ai_models.Routing(alice.user_id, ("verified-alternative",), False).record("available", "verified-alternative")
        assert client.get("/api/ai/settings").json()["health"]["model"] == "verified-alternative"
        health = client.get("/api/ai/health")
        assert health.headers["Cache-Control"] == "private, no-store"
        assert health.json()["health"] == {"status": "available", "model": "verified-alternative"}
        caller = bob
        assert client.get("/api/ai/settings").json()["preference"] == {"model": None, "fallback": True}
        assert client.get("/api/ai/settings").json()["health"] is None
        assert client.get("/api/ai/health").json() == {"health": None}
        rows[bob.access_token]["researchgraph_ai"] = {"model": "unauthorized", "fallback": "true"}
        assert client.get("/api/ai/settings").json()["preference"] == {"model": None, "fallback": True}
    finally:
        main.app.dependency_overrides.pop(main.get_authenticated_caller, None)


@pytest.mark.parametrize("status,category,retryable,enabled,alternative_ok,expected", [
    (429, "rate_limit_or_quota", True, True, True, ["verified-primary", "verified-primary", "verified-alternative"]),
    (503, "provider_unavailable", True, True, True, ["verified-primary", "verified-primary", "verified-alternative"]),
    (429, "quota_exhausted", False, True, True, ["verified-primary"]),
    (401, "invalid_api_key", False, True, True, ["verified-primary"]),
    (403, "permission_error", False, True, True, ["verified-primary"]),
    (400, "invalid_config_or_request", False, True, True, ["verified-primary"]),
    (503, "provider_unavailable", True, False, True, ["verified-primary", "verified-primary"]),
    (503, "provider_unavailable", True, True, False,
     ["verified-primary", "verified-primary", "verified-alternative", "verified-alternative"]),
])
def test_text_routing_uses_bounded_retry_then_compatible_alternative(
    monkeypatch, configured, status, category, retryable, enabled, alternative_ok, expected,
):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.models = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def generate_content(self, *, model, **kwargs):
            calls.append(model)
            if model == "verified-alternative" and alternative_ok:
                return SimpleNamespace(text="answer")
            raise pipeline.AIProviderRequestError("fake", category=category, status_code=status, retryable=retryable)

    monkeypatch.setattr(genai, "Client", Client)
    routing = ai_models.Routing("test-owner", ai_models.models(), enabled)
    token = ai_models.route.set(routing)
    try:
        provider = pipeline.GeminiProvider()
        prompt = [{"role": "user", "content": "Test prompt"}]
        if expected[-1] == "verified-alternative" and alternative_ok:
            assert provider.complete(prompt, sleep_fn=lambda _: None) == "answer"
            assert routing.result == {"status": "available", "model": "verified-alternative", "fallback_used": True}
        else:
            with pytest.raises(pipeline.AIProviderRequestError):
                provider.complete(prompt, sleep_fn=lambda _: None)
            assert routing.result["status"] != "available"
        assert calls == expected
    finally:
        ai_models.route.reset(token)


@pytest.mark.parametrize("rpm,tpm", [(3, 1000), (100, 100)])
def test_request_budget_enforces_concurrent_rpm_and_estimated_tpm(rpm, tpm):
    now = 10
    budget = ai_models.RequestBudget(clock=lambda: now)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: budget.reserve(rpm, tpm, 30), range(8)))
    assert results.count(0) == 3
    assert results.count(60) == 5
    now = 70
    assert budget.reserve(3, 100, 100) == 0
    assert budget.reserve(3, 100, 1) == 60
    now = 130
    assert budget.reserve(3, 100, 101) == float("inf")


def test_google_retry_hint_and_explicit_daily_quota():
    class GoogleError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"
        response_json = {"error": {"details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "31.5s"},
        ]}}
    error = GoogleError()
    mapped = pipeline._classify_gemini_api_error(error, "generate_content")
    assert mapped.retryable and mapped.rate_limit_metadata["retry_after"] == "31.5"
    error.response_json = {"error": {"details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProject"}]},
    ]}}
    exhausted = pipeline._classify_gemini_api_error(error, "generate_content")
    assert exhausted.category == "quota_exhausted"
    assert exhausted.retryable is False


def test_rag_uses_authenticated_preference_and_returns_model_used(monkeypatch, configured):
    owner = AuthenticatedCaller("00000000-0000-0000-0000-000000000001", "caller-token")
    monkeypatch.setattr(main, "_enforce_user_rate_limit", lambda *args: None)

    def preference(caller):
        assert caller == owner
        return ai_models.ModelPreference(model="verified-alternative", fallback=False)

    def generate(request, caller):
        routing = ai_models.route.get()
        assert routing.candidates == ("verified-alternative", "verified-primary")
        assert routing.fallback is False
        routing.record("available", "verified-alternative", fallback_used=False)
        return {"answer": "answer"}

    monkeypatch.setattr(ai_models, "preferences", preference)
    monkeypatch.setattr(main, "_rag", generate)
    result = main.rag(main.RagRequest(question="Test question"), owner)
    assert result["ai"] == {"status": "available", "model": "verified-alternative", "fallback_used": False}
    assert ai_models.route.get() is None
    assert ai_models.health("different-owner") is None


@pytest.mark.parametrize("status,category", [(429, "rate_limit_or_quota"), (503, "provider_unavailable")])
def test_rag_returns_controlled_error_after_both_models_fail(monkeypatch, configured, status, category):
    monkeypatch.setenv("GEMINI_TEXT_MODELS", "verified-primary,verified-alternative,unused-third")
    owner = AuthenticatedCaller("00000000-0000-0000-0000-000000000001", "caller-token")
    monkeypatch.setattr(main, "_enforce_user_rate_limit", lambda *args: None)
    monkeypatch.setattr(ai_models, "preferences", lambda caller: ai_models.ModelPreference())
    attempts = []

    class Client:
        def __init__(self, **kwargs):
            self.models = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def generate_content(self, *, model, **kwargs):
            attempts.append(model)
            raise pipeline.AIProviderRequestError(
                "private raw provider text", category=category, status_code=status, retryable=True,
            )

    def retrieve_without_generated_answer(request, caller):
        with pytest.raises(pipeline.AIProviderRequestError):
            pipeline.GeminiProvider().complete(
                [{"role": "user", "content": request.question}], max_retries=0,
            )
        return {"answer_type": "retrieval_only", "answer": "Retrieved passages"}

    monkeypatch.setattr(genai, "Client", Client)
    monkeypatch.setattr(main, "_rag", retrieve_without_generated_answer)
    with pytest.raises(HTTPException) as error:
        main.rag(main.RagRequest(question="Test question"), owner)
    assert error.value.status_code == status
    assert "private raw provider text" not in error.value.detail
    assert attempts == ["verified-primary", "verified-alternative"]
    assert ai_models.route.get() is None


def test_lower_embedding_default_and_budget_aware_batching(monkeypatch, configured):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("GEMINI_EMBED_TPM")
    assert ai_models.embedding_tpm() == 20_000
    monkeypatch.setenv("GEMINI_EMBED_TPM", "7")
    calls = []
    provider = pipeline.GeminiProvider()

    def generate(**kwargs):
        assert kwargs["operation"] == "embed_content"
        calls.append(kwargs["embedding_tokens"])
        batch_size = 2 if len(calls) == 1 else 1
        return SimpleNamespace(embeddings=[
            SimpleNamespace(values=[float(len(calls))] * 768) for _ in range(batch_size)
        ])

    monkeypatch.setattr(provider, "_run_with_retry", generate)
    vectors = provider.embed(["éé", "abc", "界界"])
    assert [vector[0] for vector in vectors] == [1, 1, 2]
    assert calls == [7, 6]
    with pytest.raises(pipeline.AIProviderRequestError, match="exceeds"):
        provider.embed(["ok", "界界界"])
    assert calls == [7, 6]


def test_embedding_client_uses_fixed_model_and_reserves_estimated_tokens(monkeypatch, configured):
    calls = []
    budget = ai_models.RequestBudget()
    monkeypatch.setattr(ai_models, "embedding_budget", budget)
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("GEMINI_EMBED_TPM", "9")
    monkeypatch.setenv("GEMINI_BUDGET_WAIT_SECONDS", "0")

    class Client:
        def __init__(self, **kwargs):
            self.models = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def embed_content(self, *, model, config, **kwargs):
            calls.append((model, config.task_type))
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.0] * 768)])

    monkeypatch.setattr(genai, "Client", Client)
    token = ai_models.route.set(ai_models.Routing("test-owner", ("verified-alternative",), True))
    try:
        provider = pipeline.GeminiProvider()
        provider.embed(["abc"], task_type="RETRIEVAL_DOCUMENT")
        provider.embed(["abcdef"], task_type="RETRIEVAL_QUERY")
        with pytest.raises(pipeline.AIProviderRequestError, match="budget reached"):
            provider.embed(["abc"])
        assert calls == [("gemini-embedding-001", "RETRIEVAL_DOCUMENT"), ("gemini-embedding-001", "RETRIEVAL_QUERY")]
    finally:
        ai_models.route.reset(token)


def test_graph_extraction_defaults_to_sequential_batches(monkeypatch, configured):
    monkeypatch.delenv("RAG_GRAPH_MAX_WORKERS", raising=False)
    monkeypatch.setenv("RAG_GRAPH_EXTRACT_BATCH_SIZE", "1")
    monkeypatch.setattr(pipeline, "ThreadPoolExecutor", lambda **kw: pytest.fail("Unexpected parallel extraction"))
    batches = []
    monkeypatch.setattr(pipeline, "_extract_graph_batch",
                        lambda provider, title, batch: batches.append(batch) or {"entities": [], "relationships": []})
    pipeline.extract_graph_with_diagnostics(
        {"id": "paper", "title": "Paper"},
        [{"id": "a", "text": "one", "metadata": {}}, {"id": "b", "text": "two", "metadata": {}}],
    )
    assert len(batches) == 2
