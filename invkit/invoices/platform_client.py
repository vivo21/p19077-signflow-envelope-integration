"""电子发票平台 HTTP 客户端。

v1 已实现 requests 调用、429 三次退避重试与超时配置；尚未实现熔断持久状态。
"""
import time

import requests
from django.conf import settings


class PlatformError(Exception):
    def __init__(self, code="platform_unavailable", detail="", http_status=502):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail
        self.http_status = http_status


class PlatformClient:
    def __init__(self, base_url=None, timeout=None):
        self.base_url = (base_url or settings.INVKIT_PLATFORM_URL).rstrip("/")
        self.timeout = timeout or settings.INVKIT_PLATFORM_TIMEOUT

    def _request(self, method, path, payload=None, headers=None):
        url = self.base_url + path
        max_retries = 3
        for attempt in range(max_retries + 1):
            try:
                response = requests.request(
                    method,
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise PlatformError("platform_unavailable", str(exc)) from exc

            if response.status_code == 429:
                if attempt < max_retries:
                    delay = settings.INVKIT_RETRY_BASE_SECONDS * (2 ** attempt)
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit():
                        delay = int(retry_after)
                    time.sleep(delay)
                    continue
                raise PlatformError("platform_rate_limited", "429 retry exhausted", http_status=502)

            if response.status_code >= 500:
                raise PlatformError("platform_unavailable", f"provider HTTP {response.status_code}")

            return response

        raise PlatformError("platform_unavailable", "unreachable")

    def create_invoice(self, payload, idempotency_key):
        response = self._request(
            "POST",
            "/platform/invoices",
            payload=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        if response.status_code not in (200, 201, 202):
            raise PlatformError("platform_rejected", response.text[:500], http_status=502)
        return response.json()

    def get_invoice(self, application_no):
        response = self._request("GET", f"/platform/invoices/{application_no}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise PlatformError("platform_unavailable", response.text[:500], http_status=502)
        return response.json()

    def create_red_reversal(self, platform_invoice_no, payload, idempotency_key):
        response = self._request(
            "POST",
            f"/platform/invoices/{platform_invoice_no}/red-reversals",
            payload=payload,
            headers={"Idempotency-Key": idempotency_key},
        )
        if response.status_code not in (200, 201, 202):
            raise PlatformError("platform_rejected", response.text[:500], http_status=502)
        return response.json()

    def list_invoices(self, date_text):
        response = self._request("GET", f"/platform/invoices?date={date_text}")
        if response.status_code != 200:
            raise PlatformError("platform_unavailable", response.text[:500], http_status=502)
        data = response.json()
        return data.get("invoices", []) if isinstance(data, dict) else data
