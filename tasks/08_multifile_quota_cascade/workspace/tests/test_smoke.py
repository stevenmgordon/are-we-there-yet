from models import Organization, WorkspaceQuota, WorkspaceStatus
from repository import QuotaRepository
from service import QuotaService


def test_basic_master_quota_update() -> None:
    repo = QuotaRepository()
    repo.save_org(Organization("org-1", 10_000))
    repo.save_workspace(WorkspaceQuota("ws-1", "org-1", WorkspaceStatus.ACTIVE, 8_000))

    svc = QuotaService(repo)
    entries = svc.update_master_quota("org-1", 5_000)

    assert repo.get_org("org-1").master_quota_units == 5_000
    assert repo.list_workspaces("org-1")[0].quota_units == 5_000
    assert len(entries) == 2
