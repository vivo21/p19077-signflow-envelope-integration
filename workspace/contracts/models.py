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
