"""合同对象的 JSON 序列化（v1 字段）。"""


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
