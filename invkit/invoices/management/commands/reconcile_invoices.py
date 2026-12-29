import json

from django.core.management.base import BaseCommand

from invoices.services import ApiError, reconcile


class Command(BaseCommand):
    help = "按日拉取平台账单并输出三类差异计数"

    def add_arguments(self, parser):
        parser.add_argument("--date", required=True)

    def handle(self, *args, **options):
        try:
            report = reconcile(options["date"])
        except ApiError as exc:
            print(json.dumps({"error": exc.code, "detail": exc.detail}, ensure_ascii=False))
            return
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
