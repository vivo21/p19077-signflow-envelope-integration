import json

from django.core.management.base import BaseCommand

from invoices.services import poll_pending_invoices


class Command(BaseCommand):
    help = "轮询平台补齐丢失的回调，并按次数递增退避"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=1000)

    def handle(self, *args, **options):
        summary = poll_pending_invoices(limit=options["limit"])
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
