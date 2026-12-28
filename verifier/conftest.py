"""verifier 的 pytest 配置。

必须通过 run_verifier.py 启动（它会先起 InkSeal mock 并注入环境变量）。
候选工程目录通过 CANDIDATE_ROOT 指定（默认 ../workspace）。
"""
import os
import sys
from pathlib import Path

import pytest

VERIFIER_DIR = Path(__file__).resolve().parent
if str(VERIFIER_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFIER_DIR))

CANDIDATE_ROOT = os.environ.get("CANDIDATE_ROOT") or str(VERIFIER_DIR.parent / "workspace")
CANDIDATE_ROOT = str(Path(CANDIDATE_ROOT).resolve())
if CANDIDATE_ROOT not in sys.path:
    sys.path.insert(0, CANDIDATE_ROOT)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from contracts.models import Contract, User  # noqa: E402

from helpers import Api, provider_admin  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_provider():
    """每个用例开始前把 InkSeal mock 清成干净状态。"""
    provider_admin().reset()
    yield


@pytest.fixture
def api():
    return Api()


@pytest.fixture
def legal(db):
    return User.objects.create(name="法务甲", role="legal")


@pytest.fixture
def viewer(db):
    return User.objects.create(name="只读乙", role="viewer")


@pytest.fixture
def legal2(db):
    return User.objects.create(name="法务丙", role="legal")
