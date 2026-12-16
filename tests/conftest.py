import pytest

from ceh.harness import service as svc_mod
from ceh.packs.gtm.simulator import SimConfig, simulate


@pytest.fixture
def svc(tmp_path):
    return svc_mod.Service(home=tmp_path / "home", reports_dir=tmp_path / "reports", require_certified=False)


@pytest.fixture
def owner():
    return svc_mod.HumanSignature("Test Owner", svc_mod._CLI_TOKEN)


@pytest.fixture
def dataset(svc):
    df, truth = simulate(SimConfig(seed=7))
    return svc.register_dataset(df, truth, label="test"), truth


@pytest.fixture
def plan(dataset):
    ds, _ = dataset
    return dict(
        title="t", question="q", decision="d", dataset_id=ds, design="staggered_rollout",
        primary_metric="pipeline_k", secondary_metrics=["activities"], owner="Test Owner",
        guardrails=[{"metric": "reply_rate", "non_inferiority_margin": -0.01}], segments=["tenure_band"],
        roi={"win_rate": 0.25, "gross_margin": 0.7, "license_cost_per_seller_quarter_k": 0.3},
    )
