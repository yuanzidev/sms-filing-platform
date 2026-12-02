"""按短信签名统一管理的资质级别。"""

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class GlobalSignatureLevel(SQLModel, table=True):
    __tablename__ = "global_signature_level"

    signature: str = Field(primary_key=True, max_length=200)
    levels: list[str] = Field(default_factory=list, sa_column=Column(JSONB, nullable=False, server_default="[]"))
