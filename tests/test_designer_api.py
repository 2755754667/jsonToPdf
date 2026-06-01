import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Job, JobStatus, PdfTemplate, User
from app.db.session import get_db
from app.main import app
from app.services.design_schema import DESIGN_TEMPLATE_NAME


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with TestingSessionLocal() as session:
        yield session


@pytest.fixture()
def client(db_session, monkeypatch):
    def override_get_db():
        yield db_session

    enqueued = []

    def fake_enqueue(job_id: str):
        enqueued.append(job_id)

    app.dependency_overrides[get_db] = override_get_db
    app.state.failure_session_factory = sessionmaker(bind=db_session.get_bind(), autoflush=False, expire_on_commit=False)
    monkeypatch.setattr("app.api.designer.enqueue_generate_pdf", fake_enqueue)
    with TestClient(app) as test_client:
        test_client.enqueued_jobs = enqueued
        yield test_client
    app.dependency_overrides.clear()
    if hasattr(app.state, "failure_session_factory"):
        delattr(app.state, "failure_session_factory")


def valid_design():
    return {
        "schema_version": "1.0",
        "document": {
            "title": "Demo",
            "page": {
                "size": "A4",
                "margin": {"top": 24, "right": 24, "bottom": 24, "left": 24},
            },
            "theme": {
                "font_family": "Noto Sans CJK SC",
                "primary_color": "#0f766e",
                "text_color": "#172033",
            },
        },
        "sample_data": {"profile": {"name": "Alice"}},
        "sections": [
            {
                "id": "section-1",
                "type": "flow",
                "name": "Intro",
                "style": {"padding": 24},
                "components": [
                    {
                        "id": "h1",
                        "type": "heading",
                        "content": {"text": "Hello"},
                        "style": {"level": 1},
                    }
                ],
            }
        ],
    }


def test_validate_design_reports_success(client):
    response = client.post(
        "/designer/validate",
        json={"design": valid_design(), "data": {"profile": {"name": "Alice"}}},
    )

    assert response.status_code == 200
    assert response.json() == {"valid": True, "errors": [], "warnings": []}


def test_validate_design_reports_schema_errors(client):
    design = valid_design()
    design["schema_version"] = "9.0"

    response = client.post("/designer/validate", json={"design": design, "data": {}})

    assert response.status_code == 200
    assert response.json()["valid"] is False
    assert response.json()["errors"][0]["path"] == "schema_version"


def test_create_designer_job_persists_dynamic_design(client, db_session):
    response = client.post(
        "/designer/jobs",
        json={"design": valid_design(), "data": {"profile": {"name": "Alice"}}},
    )

    assert response.status_code == 202
    body = response.json()
    job = db_session.get(Job, body["id"])
    assert body["status"] == JobStatus.queued.value
    assert body["template_name"] == DESIGN_TEMPLATE_NAME
    assert job.template_name == DESIGN_TEMPLATE_NAME
    assert job.input_data["design"]["schema_version"] == "1.0"
    assert job.input_data["data"]["profile"]["name"] == "Alice"
    assert client.enqueued_jobs == [body["id"]]


def test_create_designer_job_with_user_key_links_user_and_design_template(client, db_session):
    """验证动态设计任务也会关联用户、特殊模板和模板额度 scope。"""
    response = client.post(
        "/designer/jobs",
        json={"design": valid_design(), "data": {"profile": {"name": "Alice"}}},
        headers={"X-User-Key": "designer-user"},
    )

    assert response.status_code == 202
    body = response.json()
    user = db_session.query(User).filter_by(user_key="designer-user").one()
    template = db_session.query(PdfTemplate).filter_by(template_name=DESIGN_TEMPLATE_NAME).one()
    job = db_session.get(Job, body["id"])
    assert job.user_id == user.id
    assert job.template_id == template.id
    assert job.client_key == "user:designer-user"
    assert job.quota_scope_type == "template"
    assert job.quota_scope_key == template.id


def test_designer_page_returns_html(client):
    response = client.get("/designer")

    assert response.status_code == 200
    assert "DocForge Designer" in response.text
    assert "/designer/assets/catalog.js" in response.text
    assert "/designer/assets/app.js" in response.text


def test_designer_assets_are_served(client):
    css_response = client.get("/designer/assets/styles.css")
    catalog_response = client.get("/designer/assets/catalog.js")
    components_response = client.get("/designer/assets/components.js")
    js_response = client.get("/designer/assets/app.js")

    assert css_response.status_code == 200
    assert "designer-shell" in css_response.text
    assert catalog_response.status_code == 200
    assert "work_experience" in catalog_response.text
    assert "implementation_plan" in catalog_response.text
    assert components_response.status_code == 200
    assert "componentHtml" in components_response.text
    assert js_response.status_code == 200
    assert "createDefaultDesign" in js_response.text
