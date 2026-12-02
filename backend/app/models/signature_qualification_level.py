"""按单位与签名统一管理资质级别。"""

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class SignatureQualificationLevel(SQLModel, table=True):
    __tablename__ = "signature_qualification_level"

    identity: str = Field(primary_key=True, max_length=200)
    signature: str = Field(primary_key=True, max_length=200)
    levels: list[str] = Field(default_factory=list, sa_column=Column(JSONB, nullable=False, server_default="[]"))
