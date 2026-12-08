"""API 集成测试公共设施：内存数据库 + 真实路由 + 鉴权依赖覆盖。"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db


@pytest.fixture
def session_factory():
    """每个用例使用独立的 SQLite 内存库，避免接触本地 MySQL。"""
    import app.models  # noqa: F401  确保全部模型注册到 metadata

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    yield factory
    engine.dispose()


@pytest.fixture
def db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client_factory(session_factory):
    """构建只挂载目标路由的测试应用，避免导入 app.main 的数据库副作用。"""
    def build(router, prefix, auth_dependency, identity):
        app = FastAPI()
        app.include_router(router, prefix=prefix)

        def override_get_db():
            session = session_factory()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[auth_dependency] = lambda: identity
        return TestClient(app)

    return build
