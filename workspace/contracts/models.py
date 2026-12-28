from django.db import models


class User(models.Model):
    """签约台内部用户；role 只有 legal / viewer 两种。"""

    ROLE_CHOICES = [("legal", "法务"), ("viewer", "只读")]

    name = models.CharField(max_length=60)
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="viewer")

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.name}({self.role})"


class Contract(models.Model):
    STATUS_CHOICES = [
        ("draft", "草稿"),
        ("sent", "已发起"),
        ("signed", "已签署"),
        ("declined", "已拒签"),
        ("voided", "已作废"),
    ]

    code = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=120)
    counterparty = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="draft")
    due_at = models.DateTimeField()
    document_name = models.CharField(max_length=120)
    document_bytes = models.BinaryField()
    document_sha256 = models.CharField(max_length=64)
    document_size = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # 联调展示字段（均可空；其余状态存在独立表里）
    envelope_id = models.CharField(max_length=64, null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.code} [{self.status}]"


class Signer(models.Model):
    contract = models.ForeignKey(Contract, related_name="signers", on_delete=models.CASCADE)
    name = models.CharField(max_length=60)
    email = models.CharField(max_length=120)
    order = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["contract", "order"], name="uniq_contract_signer_order"),
        ]

    def __str__(self):
        return f"{self.order}. {self.name}"


class IntegrationKv(models.Model):
    """联调用的键值缓存（token 以 JSON 存在 value 里）。"""

    key = models.CharField(max_length=64, unique=True)
    value = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)


class EnvelopeIntent(models.Model):
    """合同的发起意图：保存稳定的 Idempotency-Key。"""

    contract = models.OneToOneField(Contract, related_name="intent", on_delete=models.CASCADE)
    key = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CallbackReceipt(models.Model):
    """已落库的回调回执（event_id 唯一）。"""

    event_id = models.CharField(max_length=64, unique=True)
    # TASK C3 只要求 event 是字符串（任意长度）；未知事件也要登记，故用 TextField。
    event = models.TextField()
    envelope_id = models.CharField(max_length=64)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)


class EnvelopeProgress(models.Model):
    """每份合同最近一次被接受回调的 occurred_at。"""

    contract = models.OneToOneField(Contract, related_name="progress", on_delete=models.CASCADE)
    last_event_at = models.DateTimeField(null=True, blank=True)


class SignedArtifact(models.Model):
    """已下载并校验通过的签署文档。"""

    contract = models.OneToOneField(Contract, related_name="artifact", on_delete=models.CASCADE)
    data = models.BinaryField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
