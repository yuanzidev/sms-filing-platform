"""CRUD operations for QualificationInfo."""

import uuid
from datetime import datetime
from typing import Literal

from sqlmodel import Session, and_, col, func, or_, select

from app.models import (
    GlobalSignatureLevel,
    QualificationInfo,
    QualificationInfoCreate,
    QualificationInfoUpdate,
    SignatureSeriesRule,
)


def matching_series_names(
    session: Session, signature: str | None, rules: list[SignatureSeriesRule] | None = None
) -> list[str]:
    if not signature:
        return []
    if rules is None:
        rules = list(session.exec(select(SignatureSeriesRule)).all())
    matches = [rule for rule in rules if rule.pattern in signature]
    matches.sort(key=lambda rule: (-len(rule.pattern), rule.pattern))
    return list(dict.fromkeys(rule.series_name for rule in matches))


def qualification_signature_key(item: QualificationInfo) -> tuple[str, ...]:
    """同一条资质的判定键：证件号/企业名 + 签名 + 责任人 + 模板 + 引流信息。"""
    entity_key = (item.cert_number or "").strip() or (item.enterprise_name or "").strip()
    responsible_key = (
        (item.responsible_cert_number or "").strip()
        or (item.responsible_name or "").strip()
    )
    short_link = (item.diversion_short_link or item.link_address or "").strip()
    return (
        entity_key,
        (item.sms_signature or "").strip(),
        responsible_key,
        (item.sms_template_content or "").strip(),
        (item.diversion_number or "").strip(),
        (item.diversion_number_2 or "").strip(),
        short_link,
        (item.diversion_long_link or "").strip(),
    )


def apply_managed_signature_levels(session: Session, item: QualificationInfo) -> None:
    signature = (item.sms_signature or "").strip()
    if signature:
        managed = session.get(GlobalSignatureLevel, signature)
        if managed:
            item.qualification_levels = managed.levels


def reclassify_qualifications(session: Session) -> None:
    rules = list(session.exec(select(SignatureSeriesRule)).all())
    for item in session.exec(select(QualificationInfo)).all():
        names = matching_series_names(session, item.sms_signature, rules)
        if item.signature_series_names != names:
            item.signature_series_names = names
            item.signature_series = names[0] if names else None
            session.add(item)


def get_qualification(*, session: Session, id: uuid.UUID) -> QualificationInfo | None:
    item = session.get(QualificationInfo, id)
    return item if item and not item.archived else None


def list_qualifications(
    *,
    session: Session,
    skip: int = 0,
    limit: int = 20,
    enterprise_name: str | None = None,
    cert_number: str | None = None,
    identity_cert_number: str | None = None,
    sms_signature: str | None = None,
    sms_signature_mode: Literal["contains", "exact"] = "contains",
    diversion_info: str | None = None,
    library: Literal["primary", "backup"] = "primary",
    backup_status: Literal["all", "pending", "promoted"] = "all",
    source_batch_id: uuid.UUID | None = None,
    imported_by_id: uuid.UUID | None = None,
    signature_series: str | None = None,
    qualification_level: Literal["P0", "P1", "P2"] | None = None,
    business_type: str | None = None,
    business_attribute: str | None = None,
) -> tuple[list[QualificationInfo], int]:
    query = select(QualificationInfo).where(QualificationInfo.archived == False)  # noqa: E712
    if library == "primary":
        query = query.where(QualificationInfo.library == "primary")
    elif backup_status == "pending":
        query = query.where(QualificationInfo.library == "backup")
    elif backup_status == "promoted":
        query = query.where(
            QualificationInfo.library == "primary",
            QualificationInfo.promoted_from_library == "backup",
        )
    else:
        query = query.where(
            or_(
                QualificationInfo.library == "backup",
                and_(
                    QualificationInfo.library == "primary",
                    QualificationInfo.promoted_from_library == "backup",
                ),
            )
        )
    if source_batch_id is not None:
        query = query.where(QualificationInfo.source_batch_id == source_batch_id)
    if imported_by_id is not None:
        query = query.where(QualificationInfo.imported_by_id == imported_by_id)

    if enterprise_name:
        query = query.where(QualificationInfo.enterprise_name.contains(enterprise_name))
    if signature_series:
        query = query.where(col(QualificationInfo.signature_series_names).contains([signature_series]))
    if qualification_level:
        query = query.where(col(QualificationInfo.qualification_levels).contains([qualification_level]))
    if business_type:
        query = query.where(QualificationInfo.business_type == business_type)
    if business_attribute:
        query = query.where(QualificationInfo.business_attribute == business_attribute)
    if cert_number:
        query = query.where(QualificationInfo.cert_number.contains(cert_number))
    if identity_cert_number:
        query = query.where(
            or_(
                col(QualificationInfo.legal_representative_cert_number).contains(
                    identity_cert_number
                ),
                col(QualificationInfo.responsible_cert_number).contains(
                    identity_cert_number
                ),
                col(QualificationInfo.handler_cert_number).contains(
                    identity_cert_number
                ),
            )
        )
    if sms_signature:
        query = query.where(
            QualificationInfo.sms_signature == sms_signature
            if sms_signature_mode == "exact"
            else QualificationInfo.sms_signature.contains(sms_signature)
        )
    if diversion_info:
        query = query.where(
            or_(
                QualificationInfo.diversion_number.contains(diversion_info),
                QualificationInfo.diversion_number_2.contains(diversion_info),
                QualificationInfo.diversion_short_link.contains(diversion_info),
                QualificationInfo.diversion_long_link.contains(diversion_info),
                QualificationInfo.link_address.contains(diversion_info),
            )
        )

    count = session.exec(select(func.count()).select_from(query.subquery())).one()
    results = session.exec(
        query.order_by(QualificationInfo.created_at.desc()).offset(skip).limit(limit)
    ).all()
    return list(results), count


def create_qualification(
    *, session: Session, create: QualificationInfoCreate, imported_by_id: uuid.UUID | None = None,
    imported_by_name: str | None = None,
) -> QualificationInfo:
    db_obj = QualificationInfo.model_validate(create)
    db_obj.imported_by_id = imported_by_id
    db_obj.imported_by_name = imported_by_name
    db_obj.signature_series_names = matching_series_names(session, db_obj.sms_signature)
    db_obj.signature_series = db_obj.signature_series_names[0] if db_obj.signature_series_names else None
    apply_managed_signature_levels(session, db_obj)
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return db_obj


def update_qualification(
    *, session: Session, db_obj: QualificationInfo, update: QualificationInfoUpdate
) -> QualificationInfo:
    data = update.model_dump(exclude_unset=True)
    db_obj.sqlmodel_update(data)
    db_obj.signature_series_names = matching_series_names(session, db_obj.sms_signature)
    db_obj.signature_series = db_obj.signature_series_names[0] if db_obj.signature_series_names else None
    apply_managed_signature_levels(session, db_obj)
    session.add(db_obj)
    session.commit()
    session.refresh(db_obj)
    return db_obj


def delete_qualification(*, session: Session, db_obj: QualificationInfo) -> None:
    # 保留历史报备与子端口占用的外键引用，列表及详情不再展示该资质。
    db_obj.archived = True
    session.add(db_obj)
    session.commit()


def get_qualifications_by_signatures(
    *,
    session: Session,
    signatures: list[str],
    imported_start: datetime | None = None,
    imported_end: datetime | None = None,
    library: Literal["primary", "backup"] = "primary",
    business_type: str | None = None,
    business_attribute: str | None = None,
) -> tuple[list[QualificationInfo], list[str]]:
    query = select(QualificationInfo).where(
        QualificationInfo.sms_signature.in_(signatures),
        QualificationInfo.library == library,
        QualificationInfo.archived == False,  # noqa: E712
    )
    if imported_start is not None:
        query = query.where(QualificationInfo.created_at >= imported_start)
    if imported_end is not None:
        query = query.where(QualificationInfo.created_at < imported_end)
    if business_type:
        query = query.where(QualificationInfo.business_type == business_type)
    if business_attribute:
        query = query.where(QualificationInfo.business_attribute == business_attribute)
    # 按导入顺序返回（同一次导入的记录时间相同，以导入行号定序），不再按签名分组。
    results = session.exec(
        query.order_by(QualificationInfo.created_at.asc(), QualificationInfo.import_row_no.asc())
    ).all()
    matched_sigs = {item.sms_signature for item in results if item.sms_signature}
    unmatched = [s for s in signatures if s not in matched_sigs]
    return list(results), unmatched
