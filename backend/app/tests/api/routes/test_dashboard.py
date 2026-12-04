"""Tests for dashboard API."""

import uuid

from fastapi.testclient import TestClient

from app.core.config import settings


def test_dashboard_port_counts_use_port_info(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    marker = uuid.uuid4().hex[:8]
    main_port_number = f"1069{marker}"

    for sub_port_number in (None, f"88{marker[:4]}"):
        payload = {
            "carrier": "中国移动",
            "main_port_number": main_port_number,
            "enterprise_name": f"统计测试企业{marker}",
            "port_type": "普通短信端口",
        }
        if sub_port_number:
            payload["sub_port_number"] = sub_port_number
        r = client.post(
            f"{settings.API_V1_STR}/port-info",
            headers=superuser_token_headers,
            json=payload,
        )
        assert r.status_code == 200, r.text

    r = client.get(
        f"{settings.API_V1_STR}/dashboard/stats",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["main_port_count"] >= 1
    assert body["sub_port_count"] >= 1


def test_dashboard_recent_changes_with_existing_task(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """回归：FilingTaskPublic.library 为必填，构造时漏传会导致首页最近变更 500。"""
    from datetime import datetime, timezone

    from sqlmodel import Session, select

    from app.core.db import engine
    from app.models import FilingTask, User

    marker = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        operator = session.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).one()
        task = FilingTask(
            task_name=f"最近变更回归{marker}",
            library="primary",
            qualification_count=1,
            port_count=1,
            export_group_name="",
            operator_id=operator.id,
            created_at=now,
            updated_at=now,
        )
        session.add(task)
        session.commit()
        task_id = task.id

    try:
        r = client.get(
            f"{settings.API_V1_STR}/dashboard/recent-changes",
            headers=superuser_token_headers,
        )
        assert r.status_code == 200, r.text
        names = [item["task_name"] for item in r.json()]
        assert f"最近变更回归{marker}" in names
    finally:
        with Session(engine) as session:
            task = session.exec(
                select(FilingTask).where(FilingTask.id == task_id)
            ).one()
            session.delete(task)
            session.commit()
