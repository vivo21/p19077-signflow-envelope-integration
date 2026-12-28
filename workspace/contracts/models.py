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
    # --- InkSeal 联调新增（均可空） ---
    envelope_id = models.CharField(max_length=64, null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True)
    submit_key = models.CharField(max_length=64, null=True, blank=True)
    signed_document = models.BinaryField(null=True, blank=True)
    signed_document_sha256 = models.CharField(max_length=64, null=True, blank=True)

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


class ProviderToken(models.Model):
    """跨进程共享的 provider 访问令牌缓存（单行，name 固定）。"""

    name = models.CharField(max_length=32, unique=True)
    access_token = models.CharField(max_length=256)
    expires_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)


class WebhookEvent(models.Model):
    """已登记的回调事件（event_id 唯一，用于持久去重）。"""

    event_id = models.CharField(max_length=64, unique=True)
    # TASK C3 只要求 event 是字符串（任意长度）；未知事件也要登记，故用 TextField。
    event = models.TextField()
    envelope_id = models.CharField(max_length=64)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
