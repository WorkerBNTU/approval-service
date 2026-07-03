import json

from app.models.approval_request import SourceType
from app.models.audit_log import AuditLog
from app.models.domain_event import DomainEvent
from app.services import approval_service


def test_audit_and_events_created(db_session):
    entity = approval_service.create_request(
        db_session,
        workspace_id="ws_audit",
        actor_user_id="usr_1",
        source_type=SourceType.publication,
        source_id="pub_audit",
        title="Audit test",
        description=None,
        reviewer_user_ids=["usr_2"],
    )
    db_session.commit()

    audits = db_session.query(AuditLog).filter(AuditLog.approval_request_id == entity.id).all()
    assert len(audits) == 1
    assert audits[0].action.value == "created"
    assert "pub_audit" in audits[0].details

    events = db_session.query(DomainEvent).filter(DomainEvent.aggregate_id == entity.id).all()
    assert len(events) == 1
    payload = json.loads(events[0].payload)
    assert payload["request_id"] == entity.id
    assert "email" not in payload
