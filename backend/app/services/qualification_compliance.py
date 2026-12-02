"""备用资质自动划入主库的保守判定规则。"""


def auto_compliance_reason(
    signature: str | None, enterprise_name: str | None, signature_type: str | None
) -> str | None:
    """仅自动认可企业全称或完整去掉“有限公司”的规范简称。"""
    if not signature or not enterprise_name or "商标" in (signature_type or ""):
        return None

    name = enterprise_name.strip()
    value = signature.strip()
    if value.startswith("【") and value.endswith("】"):
        value = value[1:-1].strip()
    if not value or not name:
        return None
    if value == name:
        return "企业全称"
    if name.endswith("有限公司") and value == name[: -len("有限公司")]:
        return "规范简称"
    return None


def compliance_failure_reason(
    signature: str | None, enterprise_name: str | None, signature_type: str | None
) -> str:
    """返回未通过自动合规判定的原因说明。"""
    if not signature or not signature.strip():
        return "短信签名为空，需人工核验"
    if not enterprise_name or not enterprise_name.strip():
        return "企业名称为空，需人工核验"
    if "商标" in (signature_type or ""):
        return "商标签名需人工核验"
    return "非企业全称或规范简称，需人工核验"
