"""合同对象的 JSON 序列化。"""


def _iso(value):
    return value.isoformat() if value is not None else None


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
        "submitted_at": _iso(contract.submitted_at),
        "signed_at": _iso(contract.signed_at),
        "declined_at": _iso(contract.declined_at),
        "voided_at": _iso(contract.voided_at),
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
