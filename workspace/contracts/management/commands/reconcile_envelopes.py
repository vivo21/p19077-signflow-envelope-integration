"""alt 实现的 reconcile_envelopes：每页 25 条、逐页跟随 next_cursor。"""
from django.core.management.base import BaseCommand, CommandError

from contracts import seal_client
from contracts.mirror import STAMP_FIELDS, apply_remote
from contracts.models import Contract

ALT_PAGE_SIZE = 25
SAVE_FIELDS = ["status", *STAMP_FIELDS, "updated_at"]


class Command(BaseCommand):
    help = "逐页拉取 InkSeal 信封并镜像到本地合同"

    def handle(self, *args, **options):
        cursor = None
        scanned = 0
        changed = 0
        try:
            while True:
                page = seal_client.fetch_page(cursor=cursor, limit=ALT_PAGE_SIZE)
                if not isinstance(page, dict):
                    raise seal_client.SealUnavailable("list payload is not an object")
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
                    if apply_remote(contract, item):
                        changed += 1
                    contract.save(update_fields=SAVE_FIELDS)
                cursor = page.get("next_cursor")
                if not cursor:
                    break
        except seal_client.SealError as exc:
            raise CommandError("reconcile_envelopes failed: %s" % exc) from exc
        self.stdout.write(f"reconciled {scanned} envelopes, {changed} changed")
