from app.checker.loader import make_loader
from app.services import target_service
from app.views.target import TargetCreate


def add(name, **fields):
    return target_service.create_target(
        TargetCreate(name=name, url=f"http://{name}.test/health", **fields)
    )


def test_loads_only_enabled_targets_as_plain_snapshots(tables):
    add("beta", interval_seconds=10, timeout_seconds=2, expected_status=204)
    add("alpha")
    add("paused", enabled=False)

    targets = make_loader(tables)()

    assert [t.name for t in targets] == ["alpha", "beta"]
    beta = targets[1]
    assert (beta.url, beta.interval_seconds, beta.timeout_seconds, beta.expected_status) == (
        "http://beta.test/health",
        10,
        2,
        204,
    )


def test_a_change_made_after_the_first_load_is_seen_by_the_next_load(tables):
    created = add("alpha")
    load = make_loader(tables)
    assert len(load()) == 1

    target_service.delete_target(created.id)

    assert load() == []
