"""逐页拉取 InkSeal 信封列表并按 envelope_id 更新本地合同状态。"""
from django.core.management.base import BaseCommand, CommandError

from contracts import inkseal
from contracts.inkseal import ProviderError
from contracts.models import Contract

PAGE_LIMIT = 50


class Command(BaseCommand):
    help = "与 InkSeal 全量对账（跟随游标翻完所有页）"

    def handle(self, *args, **options):
        cursor = None
        scanned = 0
        changed = 0
        seen_cursors = set()
        try:
            while True:
                page = inkseal.list_envelopes(cursor=cursor, limit=PAGE_LIMIT)
                if not isinstance(page, dict):
                    raise ProviderError("provider returned a non-object list payload")
                items = page.get("items") or []
                scanned += len(items)
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    envelope_id = item.get("envelope_id")
                    if not envelope_id:
                        continue
                    contract = Contract.objects.filter(envelope_id=envelope_id).first()
                    if contract is None:
                        continue
                    if inkseal.apply_provider_state(contract, item):
                        changed += 1
                    contract.save(update_fields=["status", "signed_at", "declined_at", "voided_at", "updated_at"])
                next_cursor = page.get("next_cursor")
                if not next_cursor:
                    break
                if next_cursor in seen_cursors:
                    raise ProviderError("provider returned a repeated cursor")
                seen_cursors.add(next_cursor)
                cursor = next_cursor
        except ProviderError as exc:
            raise CommandError(f"reconcile_envelopes failed: {exc}") from exc
        self.stdout.write(f"reconciled {scanned} envelopes, {changed} changed")
