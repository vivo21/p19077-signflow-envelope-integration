"""写入确定性的演示数据（可重复执行）。"""
import hashlib
from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand
from django.db import transaction

from contracts.models import Contract, Signer, User

DEMO_USERS = [
    ("林夏", "legal"),
    ("周予", "legal"),
    ("顾宁", "viewer"),
]

DEMO_CONTRACTS = [
    {
        "code": "DEMO-001",
        "title": "年度办公用品采购框架协议",
        "counterparty": "青禾商贸有限公司",
        "document_name": "demo-framework.txt",
        "document_text": "SignFlow demo contract DEMO-001: office supplies framework agreement.\n",
        "signers": [
            ("林夏", "linxia@example.com", 1),
            ("沈川", "shenchuan@example.com", 2),
        ],
    },
    {
        "code": "DEMO-002",
        "title": "仓储服务补充协议",
        "counterparty": "远帆仓储有限公司",
        "document_name": "demo-warehouse.txt",
        "document_text": "SignFlow demo contract DEMO-002: warehouse service addendum.\n",
        "signers": [
            ("周予", "zhouyu@example.com", 1),
        ],
    },
]


class Command(BaseCommand):
    help = "写入演示用户与演示合同（幂等）"

    @transaction.atomic
    def handle(self, *args, **options):
        for name, role in DEMO_USERS:
            User.objects.get_or_create(name=name, defaults={"role": role})
        due_at = datetime.now(timezone.utc) + timedelta(days=30)
        created = 0
        for spec in DEMO_CONTRACTS:
            if Contract.objects.filter(code=spec["code"]).exists():
                continue
            raw = spec["document_text"].encode("utf-8")
            contract = Contract.objects.create(
                code=spec["code"],
                title=spec["title"],
                counterparty=spec["counterparty"],
                status="draft",
                due_at=due_at,
                document_name=spec["document_name"],
                document_bytes=raw,
                document_sha256=hashlib.sha256(raw).hexdigest(),
                document_size=len(raw),
            )
            for name, email, order in spec["signers"]:
                Signer.objects.create(contract=contract, name=name, email=email, order=order)
            created += 1
        self.stdout.write(f"seed_demo: {len(DEMO_USERS)} users ensured, {created} contracts created")
