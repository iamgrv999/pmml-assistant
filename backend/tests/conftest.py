import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.main import app
from app.database.base import Base
from app.dependencies import get_db

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

@pytest.fixture(autouse=True)
def isolate_provider_environment(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "mock")
    from app.config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def block_live_router_calls(monkeypatch):
    """Unit tests must never reach the real Haiku router; tests inject fakes instead."""
    def no_live_client(settings, timeout):
        raise RuntimeError("live Bedrock router disabled in tests")

    monkeypatch.setattr("app.services.query_router._router_client", no_live_client)


@pytest.fixture(autouse=True)
def fixed_event_today(monkeypatch):
    """Event fixtures are dated around 15 Oct 2026; pin 'today' so they never age out."""
    from datetime import date

    def today():
        return date(2026, 10, 15)

    monkeypatch.setattr("app.tools.events_tool._today_kolkata", today)
    monkeypatch.setattr("app.tools.cms_catalog_tool._today_kolkata", today)


@pytest.fixture(scope="function")
async def db_session():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

@pytest.fixture
async def client(db_session):
    async def override_get_db():
        yield db_session
    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
