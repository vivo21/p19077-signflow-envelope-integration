"""合同对象的 JSON 序列化（v1 字段 + 联调展示字段）。"""


def contract_to_dict(contract):
    return {
        "id": contract.id,
        "code": contract.code,
        "title": contract.title,
        "counterparty": contract.counterparty,
        "status": contract.status,
        "due_at": contract.due_at.isoformat(),
        "created_at": contract.created_at.isoformat(),
        "updated_at": contract.updated_at.isoformat(),
        "document_name": contract.document_name,
        "document_sha256": contract.document_sha256,
        "document_size": contract.document_size,
        "envelope_id": contract.envelope_id,
        "submitted_at": contract.submitted_at.isoformat() if contract.submitted_at else None,
        "signed_at": contract.signed_at.isoformat() if contract.signed_at else None,
        "declined_at": contract.declined_at.isoformat() if contract.declined_at else None,
        "voided_at": contract.voided_at.isoformat() if contract.voided_at else None,
        "signers": [
            {
                "id": s.id,
                "name": s.name,
                "email": s.email,
                "order": s.order,
            }
            for s in contract.signers.all()
        ],
    }
