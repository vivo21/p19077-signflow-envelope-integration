import os
import sys
from pathlib import Path

import pytest

VERIFIER_DIR = Path(__file__).resolve().parent
REPO_ROOT = VERIFIER_DIR.parent
CANDIDATE_ROOT = Path(os.environ.get("CANDIDATE_ROOT", str(REPO_ROOT / "invkit"))).resolve()
for path in (str(CANDIDATE_ROOT), str(VERIFIER_DIR), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "invkit.settings")

import django  # noqa: E402

django.setup()

from invoices.models import Taxpayer  # noqa: E402

from helpers import Api, sim_admin  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_platform():
    sim_admin().reset()
    yield


@pytest.fixture
def api():
    return Api()


@pytest.fixture
def taxpayer(db):
    return Taxpayer.objects.create(
        taxpayer_no="TP0001",
        name="合成纳税人 001",
        tax_no="913100000000000001",
    )
