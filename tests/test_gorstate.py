"""The goroutine-dump classifiers, on the module paths of a release binary and of a public-source build."""

import pytest

from overhead.prod import gorflusher, gorstate

MODULES = ["github.com/SolaceDev/solace-agent-mesh-go", "github.com/SolaceProducts/solace-agent-mesh"]
WORKER_LOOP = "{m}/internal/entrypoint.(*GatewayCore).eventWorkerLoop"
MUTEX = ["sync.runtime_SemacquireMutex", "sync.(*Mutex).lockSlow"]


def dump(module: str, *stacks: tuple[int, list[str]]) -> str:
    """A `goroutine?debug=1` profile with one block per (count, frames)."""
    blocks = [f"{n} @ 0x1 0x2\n" + "\n".join(f"#\t0x{i + 1:x}\t{f.format(m=module)}+0x1f\t\t/src/x.go:{i + 1}"
                                           for i, f in enumerate(frames)) for n, frames in stacks]
    return "goroutine profile: total 9\n" + "\n\n".join(blocks)


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("frames, state", [
    ([WORKER_LOOP], "idle (waiting for an event)"),
    ([*MUTEX, "{m}/internal/store.(*Log).Append", WORKER_LOOP], "waiting on mutex in store.(*Log).Append+0x1f"),
    (["internal/poll.runtime_pollWait", "{m}/internal/entrypoint/store.(*Repo).Save", WORKER_LOOP],
     "db: store.(*Repo).Save+0x1f"),
    (["{m}/internal/entrypoint.(*GatewayCore).handle", WORKER_LOOP], "other: entrypoint.(*GatewayCore).handle+0x1f"),
])
def test_worker_state(module, frames, state):
    (_, parsed), = gorstate.groups(dump(module, (1, frames)))
    assert gorstate.worker_state(parsed) == state


@pytest.mark.parametrize("classify", [gorstate.worker_state, gorflusher.state])
def test_a_stack_without_agent_mesh_frames_is_other(classify):
    assert classify(["sync.runtime_SemacquireMutex+0x1", "example.com/fork/internal/x.Run+0x1"]) == "other"


@pytest.mark.parametrize("module", MODULES)
def test_summarize_weighs_states_by_goroutine_count(module, tmp_path):
    path = tmp_path / "gor-1.txt"
    path.write_text(dump(module, (3, [WORKER_LOOP]), (1, ["{m}/internal/entrypoint.(*GatewayCore).handle", WORKER_LOOP])))
    got = gorstate.summarize([path])
    assert got["workerSlots"] == 4
    assert got["worker"] == {"idle (waiting for an event)": 0.75, "other: entrypoint.(*GatewayCore).handle+0x1f": 0.25}


@pytest.mark.parametrize("module", MODULES)
@pytest.mark.parametrize("frames, state", [
    (["{m}/internal/entrypoint.(*PersistentEventLog).flushLoop"], "idle (waiting for tick or signal)"),
    ([*MUTEX, "{m}/internal/store.(*Log).Append"], "waiting on mutex in store.(*Log).Append+0x1f"),
])
def test_flusher_state(module, frames, state):
    (_, parsed), = gorstate.groups(dump(module, (1, frames)))
    assert gorflusher.state(parsed) == state
