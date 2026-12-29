from django.db import models


class Taxpayer(models.Model):
    taxpayer_no = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    tax_no = models.CharField(max_length=32, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "invkit_taxpayer"


class Invoice(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ISSUED = "issued"
    STATUS_DELIVERED = "delivered"
    STATUS_RED_REVERSING = "red_reversing"
    STATUS_PARTIALLY_RED = "partially_red"
    STATUS_RED_REVERSED = "red_reversed"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_PENDING, "待开票"),
        (STATUS_ISSUED, "已开票"),
        (STATUS_DELIVERED, "已交付"),
        (STATUS_RED_REVERSING, "红冲中"),
        (STATUS_PARTIALLY_RED, "部分红冲"),
        (STATUS_RED_REVERSED, "已全额红冲"),
        (STATUS_FAILED, "开票失败"),
    )

    application_no = models.CharField(max_length=64, db_index=True)
    invoice_no = models.CharField(max_length=64, unique=True)
    taxpayer = models.ForeignKey(Taxpayer, on_delete=models.PROTECT, related_name="invoices")
    buyer_title = models.CharField(max_length=120)
    buyer_tax_no = models.CharField(max_length=32)
    amount_cents = models.BigIntegerField()
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    platform_invoice_no = models.CharField(max_length=64, null=True, blank=True, db_index=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    red_reversed_at = models.DateTimeField(null=True, blank=True)
    red_amount_cents = models.BigIntegerField(default=0)
    red_pending_cents = models.BigIntegerField(default=0)
    remaining_cents = models.BigIntegerField(default=0)
    poll_attempts = models.IntegerField(default=0)
    next_poll_at = models.DateTimeField(null=True, blank=True)
    last_polled_at = models.DateTimeField(null=True, blank=True)
    issue_count = models.IntegerField(default=0)
    version = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "invkit_invoice"
        ordering = ["id"]


class RedReversal(models.Model):
    STATUS_PENDING = "pending"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_PENDING, "处理中"),
        (STATUS_SUCCEEDED, "已完成"),
        (STATUS_FAILED, "已失败"),
    )

    reversal_no = models.CharField(max_length=64, unique=True)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="reversals")
    amount_cents = models.BigIntegerField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    platform_reversal_no = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "invkit_red_reversal"
        ordering = ["id"]


class CallbackEvent(models.Model):
    event_id = models.CharField(max_length=64, unique=True)
    event_type = models.CharField(max_length=64)
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT, related_name="callbacks")
    application_no = models.CharField(max_length=64, blank=True)
    invoice_no = models.CharField(max_length=64, blank=True)
    nonce = models.CharField(max_length=64, db_index=True)
    timestamp = models.BigIntegerField()
    raw_body = models.TextField()
    payload = models.JSONField(default=dict)
    processed = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "invkit_callback_event"
        ordering = ["id"]


class LocalSequence(models.Model):
    date_key = models.CharField(max_length=16, unique=True)
    last_value = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "invkit_local_sequence"
