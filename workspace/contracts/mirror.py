"""把 provider 状态/回调镜像到本地合同（alt 实现，独立模块）。"""
from .models import EnvelopeProgress, SignedArtifact
from .seal_client import parse_time

TERMINAL = frozenset({"signed", "declined", "voided"})
EVENT_STATUS = {
    "envelope.sent": "sent",
    "envelope.signed": "signed",
    "envelope.declined": "declined",
    "envelope.voided": "voided",
}
REMOTE_STATUSES = frozenset({"sent", "signed", "declined", "voided"})
STAMP_FIELDS = ("signed_at", "declined_at", "voided_at")


def apply_remote(contract, remote):
    """sync / reconcile 共用：返回合同 status 是否发生变化。"""
    changed = False
    remote_status = remote.get("status")
    if isinstance(remote_status, str) and remote_status in REMOTE_STATUSES:
        if contract.status != remote_status and not (contract.status in TERMINAL and remote_status == "sent"):
            contract.status = remote_status
            changed = True
    for field in STAMP_FIELDS:
        value = parse_time(remote.get(field))
        if value is not None:
            setattr(contract, field, value)
    return changed


def apply_callback(contract, event, occurred_at):
    """回调状态机：终态锁死、旧事件丢弃、返回可见字段是否变化。"""
    target = EVENT_STATUS.get(event)
    if target is None:
        return False
    if contract.status in TERMINAL:
        return False
    progress, _ = EnvelopeProgress.objects.get_or_create(contract=contract)
    if progress.last_event_at is not None and occurred_at < progress.last_event_at:
        return False
    if occurred_at != progress.last_event_at:
        progress.last_event_at = occurred_at
        progress.save(update_fields=["last_event_at"])
    if target == contract.status:
        return False
    contract.status = target
    stamp = {"signed": "signed_at", "declined": "declined_at", "voided": "voided_at"}.get(target)
    if stamp:
        setattr(contract, stamp, occurred_at)
    return True


def artifact_for(contract):
    return SignedArtifact.objects.filter(contract=contract).first()
