from __future__ import annotations

import importlib.util
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


PATH = Path(__file__).parents[1] / "scripts" / "supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"
SPEC = importlib.util.spec_from_file_location("pmo1_v27_supervisor", PATH)
supervisor = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = supervisor
SPEC.loader.exec_module(supervisor)

LAUNCHER_PATH = Path(__file__).parents[1] / "scripts" / "run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"
LAUNCHER_SPEC = importlib.util.spec_from_file_location("pmo1_v16_launcher_for_supervisor_tests", LAUNCHER_PATH)
launcher = importlib.util.module_from_spec(LAUNCHER_SPEC)
assert LAUNCHER_SPEC and LAUNCHER_SPEC.loader
sys.modules[LAUNCHER_SPEC.name] = launcher
LAUNCHER_SPEC.loader.exec_module(launcher)


def ident(inode: int, *, nlink: int = 1, sha: str = "a" * 64, mode: int = stat.S_IFREG | 0o600):
    return supervisor.FileIdentity(7, inode, mode, nlink, 123, sha)


def marker_only():
    return supervisor.Snapshot(ident(1), None, None, True)


def activation():
    hashes = {
        "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "1" * 64,
        "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "2" * 64,
        "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "3" * 64,
        "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "4" * 64,
    }
    review = "d" * 64
    run_id = supervisor.compute_run_id(v27_design_review_sha256=supervisor.V27_DESIGN_REVIEW_SHA256, bootstrap_implementation_review_sha256=review)
    return supervisor.Activation("e" * 64, hashes, review, run_id)


def specs(*, recovery: bool, stdout_source: int = 1):
    targets = supervisor.RECOVERY_RESERVED if recovery else supervisor.INITIAL_RESERVED
    result = []
    for index, name in enumerate(targets):
        source = stdout_source if name == "parent_stdout_pipe_read" else 300 + index
        roles={"stdin_null":("character","read_only"),"child_stdout_pipe_write":("pipe","write_only"),"child_stderr_pipe_write":("pipe","write_only"),"authenticated_runtime":("regular","read_execute"),"authenticated_launcher":("regular","read_execute"),"child_activation_handoff":("regular","read_only"),"parent_stdout_pipe_read":("pipe","read_only"),"parent_stderr_pipe_read":("pipe","read_only"),"marker_parent_directory":("directory","read_only"),"manifest_parent_directory":("directory","read_only"),"acquisition_acceptance":("regular","read_only"),"consumed_marker":("regular","read_only"),"runtime_evidence":("regular","read_only"),"launcher_evidence":("regular","read_only"),"result_output_pipe_write":("pipe","write_only")}
        kind,access=roles[name]
        sha=(supervisor.PYTHON_EXECUTABLE_SHA256 if name=="authenticated_runtime" else ("1"*64 if name=="authenticated_launcher" else ("e"*64 if name=="acquisition_acceptance" else ("9"*64 if kind=="regular" else None))))
        result.append(supervisor.DescriptorSpec(name,source,kind,access,0o755 if name in {"authenticated_runtime","authenticated_launcher"} else (0o700 if kind=="directory" else (0o600 if kind=="regular" else None)),2 if kind=="directory" else (1 if kind=="regular" else None),52448 if name=="authenticated_runtime" else None,sha))
    return result


def manifest_raw(active=None):
    active=active or activation()
    return supervisor.canonical_bytes({"acquisition_acceptance_sha256":active.acquisition_acceptance_sha256,"artifact":"PMO1_phase_B_binding_publication_v27_stdlib_dependency_manifest","baseline_entries":[{"module_name":"sys","origin_category":"builtin"}],"dependency_entries":[],"direct_allowlist":list(supervisor.DIRECT_ALLOWLIST),"python_executable_sha256":supervisor.PYTHON_EXECUTABLE_SHA256,"python_version":supervisor.PYTHON_VERSION,"run_id":active.run_id,"schema_version":"1.0","status":"completed_pending_independent_review","stdlib_roots":list(supervisor.STDLIB_ROOTS)})


def test_01_mode_is_topology_only_and_caller_mode_is_rejected():
    assert supervisor.classify(supervisor.Snapshot(None, None, None)) == (supervisor.Mode.INITIAL, supervisor.Topology.EMPTY)
    assert supervisor.classify(marker_only()) == (supervisor.Mode.RECOVERY, supervisor.Topology.MARKER_ONLY)
    with pytest.raises(supervisor.ProtocolError, match="caller-selected"):
        supervisor.classify(marker_only(), caller_mode="recovery")


def test_02_all_legal_topologies_and_impossible_combinations_fail_closed():
    pending = ident(2)
    same_p = ident(3, nlink=2, sha="b" * 64)
    same_f = ident(3, nlink=2, sha="b" * 64)
    final = ident(4, sha="c" * 64)
    assert supervisor.classify(supervisor.Snapshot(ident(1), pending, None, True))[1] is supervisor.Topology.PENDING_ONLY
    assert supervisor.classify(supervisor.Snapshot(ident(1), same_p, same_f, True))[1] is supervisor.Topology.PENDING_FINAL_SAME_INODE
    assert supervisor.classify(supervisor.Snapshot(ident(1), None, final, True))[1] is supervisor.Topology.FINAL_ONLY
    with pytest.raises(supervisor.ProtocolError):
        supervisor.classify(supervisor.Snapshot(None, pending, None))
    with pytest.raises(supervisor.ProtocolError):
        supervisor.classify(supervisor.Snapshot(ident(1), same_p, ident(9, nlink=2, sha="b" * 64), True))


def test_03_recovery_open_plan_uses_only_fixed_nofollow_absolute_paths():
    plan = supervisor.fixed_recovery_open_plan()
    assert plan[0][1] == supervisor.PRIVATE_ROOT and plan[0][1].startswith("/")
    assert all("O_NOFOLLOW" in flags for _, _, flags in plan)
    assert {name for name, _, _ in plan} == {"component_walk", "openat", "openat_optional"}
    assert not any(supervisor.RUNTIME_PATH in item[1] or supervisor.LAUNCHER_PATH in item[1] for item in plan)


@pytest.mark.parametrize("bad", [
    ident(1, nlink=2),
    ident(1, mode=stat.S_IFLNK | 0o600),
    ident(1, mode=stat.S_IFREG | 0o644),
    supervisor.FileIdentity(7, 1, stat.S_IFREG | 0o600, 1, 1, "A" * 64),
])
def test_04_leaf_identity_rejects_wrong_link_type_mode_or_hash(bad):
    with pytest.raises(supervisor.ProtocolError):
        supervisor.classify(supervisor.Snapshot(bad, None, None, True))


def test_05_recovery_never_has_runtime_launcher_child_or_spawn_actions():
    plan = supervisor.normalize_descriptor_plan(specs(recovery=True), recovery=True)
    assert plan["child_file_actions"] == () and plan["child_inherited"] == ()
    assert set(plan["targets"]) == {"marker_parent_directory", "manifest_parent_directory", "consumed_marker", "result_output_pipe_write"}
    assert supervisor.recovery_plan(marker_only()).spawn_child is False


def test_06_marker_contract_permits_only_verification_continuation():
    active = activation(); marker = dict(supervisor.expected_marker(active))
    supervisor.validate_marker_payload(marker, activation=active)
    assert supervisor.validate_marker_bytes(supervisor.canonical_bytes(marker), active) == marker
    marker["recovery_continuation_permitted"] = False
    with pytest.raises(supervisor.ProtocolError):
        supervisor.validate_marker_payload(marker, activation=active)


@pytest.mark.parametrize("occupied", list(range(10, 15)) + list(range(32, 41)) + [-1])
def test_07_result_pipe_survives_closed_stdout_and_all_reserved_collisions(occupied):
    source = 500 if occupied == -1 else occupied
    plan = supervisor.normalize_descriptor_plan(specs(recovery=False, stdout_source=source), recovery=False)
    assert plan["result_target"] == 40 and plan["targets"]["result_output_pipe_write"] == 40


def test_08_slot40_is_parent_only_and_closed_in_child_actions():
    plan = supervisor.normalize_descriptor_plan(specs(recovery=False), recovery=False)
    assert 40 not in plan["child_inherited"]
    assert ("close", 40) in plan["child_file_actions"]
    assert plan["child_inherited"] == (0, 1, 2, 3, 4, 5)
    assert ("dup2", 15, 5) in plan["child_file_actions"]
    assert supervisor.CHILD_RESERVED["stdin_null"]==10
    assert next(item for item in specs(recovery=False) if item.logical_name=="stdin_null").kind=="character"


def test_09_terminal_line_is_canonical_bounded_and_slot40_only():
    raw = supervisor.terminal_result(acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, status="completed", manifest_sha256="c" * 64, publication_residue="none", recovered=False)
    assert raw == supervisor.canonical_bytes(json.loads(raw)) and len(raw) <= 1024
    calls = []
    assert supervisor.write_all(lambda fd, chunk: calls.append((fd, chunk)) or len(chunk), raw) == len(raw)
    assert {fd for fd, _ in calls} == {40}
    with pytest.raises(supervisor.ProtocolError):
        supervisor.write_all(lambda fd, chunk: len(chunk), raw, fd=1)


def test_10_short_write_and_broken_or_zero_progress_fail_exactly():
    raw = supervisor.terminal_result(acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, status="completed", manifest_sha256="c" * 64, publication_residue="none", recovered=False)
    calls = []
    assert supervisor.write_all(lambda fd, chunk: calls.append(len(chunk)) or min(3, len(chunk)), raw) == len(raw)
    assert len(calls) > 1
    with pytest.raises(supervisor.ProtocolError, match="progress"):
        supervisor.write_all(lambda fd, chunk: 0, raw)
    with pytest.raises(BrokenPipeError):
        supervisor.write_all(lambda fd, chunk: (_ for _ in ()).throw(BrokenPipeError()), raw)


def test_11_post_durable_output_failure_never_revokes_and_recovery_reemits():
    assert supervisor.publication_outcome(durable_committed=True, output_delivered=False) == "completed"
    raw = supervisor.terminal_result(acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, status="completed", manifest_sha256="c" * 64, publication_residue="none", recovered=True)
    assert json.loads(raw)["recovered"] is True


def test_12_pending_and_visible_not_durable_recovery_complete_without_runtime():
    pending = supervisor.recovery_plan(supervisor.Snapshot(ident(1), ident(2), None, True))
    assert pending.link_pending and pending.first_parent_fsync and not pending.spawn_child
    same = ident(3, nlink=2, sha="d" * 64)
    visible = supervisor.recovery_plan(supervisor.Snapshot(ident(1), same, same, True))
    assert visible.first_parent_fsync and not visible.spawn_child


def test_13_durable_states_remain_completed_with_exact_residue_domain():
    same = ident(3, nlink=2, sha="d" * 64)
    plan = supervisor.recovery_plan(supervisor.Snapshot(ident(1), same, same, True))
    assert plan.terminal_status == "completed" and plan.cleanup_pending and plan.first_parent_fsync
    assert supervisor.recovery_plan(supervisor.Snapshot(ident(1), None, ident(4), True)).terminal_status == "completed"
    for residue in ("none", "pending_same_inode", "cleanup_sync_uncertain"):
        supervisor.terminal_result(acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, status="completed", manifest_sha256="c" * 64, publication_residue=residue, recovered=True)


def test_14_marker_only_is_terminal_failure_without_retry():
    plan = supervisor.recovery_plan(marker_only())
    assert plan.terminal_status == "failed_consumed_no_manifest" and not plan.spawn_child
    raw = supervisor.terminal_result(acquisition_acceptance_sha256="a" * 64, run_id="b" * 64, status=plan.terminal_status, manifest_sha256=None, publication_residue="none", recovered=True)
    assert json.loads(raw)["status"] == "failed_consumed_no_manifest"


def test_15_alias_wrong_pipe_and_noncanonical_marker_fail_closed():
    bad_specs = specs(recovery=True)
    bad_specs[-1] = supervisor.DescriptorSpec("result_output_pipe_write", bad_specs[-1].source_fd, "regular", "write_only")
    with pytest.raises(supervisor.ProtocolError):
        supervisor.normalize_descriptor_plan(bad_specs, recovery=True)
    alias = specs(recovery=True)
    alias[-1] = supervisor.DescriptorSpec(alias[-1].logical_name, alias[0].source_fd, "pipe", "write_only")
    with pytest.raises(supervisor.ProtocolError):
        supervisor.normalize_descriptor_plan(alias, recovery=True)
    with pytest.raises(supervisor.ProtocolError):
        supervisor.classify(supervisor.Snapshot(ident(1), None, None, False))


def test_16_governance_chain_and_run_id_cross_equalities_are_exact():
    doc = {"v26_effective_sha256": supervisor.V26_EFFECTIVE_SHA256, "v26_request_sha256": supervisor.V26_REQUEST_SHA256, "v26_review_sha256": supervisor.V26_REVIEW_SHA256, "v27_design_review_sha256": supervisor.V27_DESIGN_REVIEW_SHA256, "v27_effective_sha256": supervisor.V27_EFFECTIVE_SHA256, "v27_request_sha256": supervisor.V27_REQUEST_SHA256}
    supervisor.validate_governance_bindings(doc)
    first = supervisor.compute_run_id(v27_design_review_sha256=supervisor.V27_DESIGN_REVIEW_SHA256, bootstrap_implementation_review_sha256="d" * 64)
    second = supervisor.compute_run_id(v27_design_review_sha256=supervisor.V27_DESIGN_REVIEW_SHA256, bootstrap_implementation_review_sha256="d" * 64)
    assert first == second and len(first) == 64
    doc["v27_effective_sha256"] = "0" * 64
    with pytest.raises(supervisor.ProtocolError, match="v27_effective"):
        supervisor.validate_governance_bindings(doc)


def test_marker_exact_bytes_mutation_matrix_rejects_every_field_and_framing():
    active = activation(); expected = supervisor.expected_marker(active)
    for key in expected:
        changed = dict(expected)
        changed[key] = False if expected[key] is not False else True
        with pytest.raises(supervisor.ProtocolError):
            supervisor.validate_marker_bytes(supervisor.canonical_bytes(changed), active)
    raw = supervisor.canonical_bytes(expected)
    for changed in (raw[:-1], raw + b"\n", b" " + raw, raw.replace(b'"artifact"', b'"artifact" :', 1)):
        with pytest.raises(supervisor.ProtocolError):
            supervisor.validate_marker_bytes(changed, active)


class FakeSyscalls:
    def __init__(self):
        self.log = []; self.next_fd = 100; self.open_fds = set(); self.data = {}; self.stats = {};self.flags={};self.inheritable={};self.unlink_error=None;self.fsync_error_after=None;self.fsync_count=0
    def _st(self, inode, mode=stat.S_IFREG | 0o600, nlink=1, size=0):
        return os.stat_result((mode, inode, 7, nlink, 0, 0, size, 0, 0, 0))
    def open(self, path, flags, mode=0, *, dir_fd=None):
        self.log.append(("open", path, flags, dir_fd)); key=(dir_fd,path)
        if key in self.data or path == "/" or (flags & os.O_CREAT):
            fd=self.next_fd;self.next_fd+=1;self.open_fds.add(fd)
            if path == "/": self.stats[fd]=self._st(10, stat.S_IFDIR|0o700, 2)
            elif flags & os.O_DIRECTORY:self.stats[fd]=self._st(abs(hash(key))%10000+20, stat.S_IFDIR|0o700, 2)
            else:
                raw=self.data.get(key,b"");self.stats[fd]=self._st(abs(hash(key))%10000+20,size=len(raw));self.data[("fd",fd)]=raw;self.data[("namefd",fd)]=key
            self.flags[fd]=flags;return fd
        raise FileNotFoundError(path)
    def close(self,fd):self.log.append(("close",fd));self.open_fds.discard(fd);self.inheritable.pop(fd,None)
    def fstat(self,fd):return self.stats[fd]
    def stat(self,path,*,dir_fd,follow_symlinks):
        for fd,key in ((fd,self.data.get(("namefd",fd))) for fd in self.stats):
            if key==(dir_fd,path):return self.stats[fd]
        if (dir_fd,path) in self.data:
            raw=self.data[(dir_fd,path)];return self._st(abs(hash((dir_fd,path)))%10000+20,size=len(raw))
        raise FileNotFoundError(path)
    def read(self,fd,size):raw=self.data.get(("fd",fd),b"");self.data[("fd",fd)]=raw[size:];return raw[:size]
    def write(self,fd,data):
        self.log.append(("write",fd,len(data)));key=self.data.get(("namefd",fd));raw=self.data.get(("fd",fd),b"")+data;self.data[("fd",fd)]=raw
        if key is not None:self.data[key]=raw;old=self.stats[fd];self.stats[fd]=self._st(old.st_ino,old.st_mode,old.st_nlink,len(raw))
        return len(data)
    def fsync(self,fd):
        self.fsync_count+=1;self.log.append(("fsync",fd))
        if self.fsync_error_after==self.fsync_count:raise OSError("fsync")
    def fchmod(self,fd,mode):self.log.append(("fchmod",fd,mode))
    def link(self,source,target,*,source_dir_fd,target_dir_fd):self.log.append(("link",source,target,source_dir_fd,target_dir_fd));raw=self.data[(source_dir_fd,source)];self.data[(target_dir_fd,target)]=raw
    def unlink(self,path,*,dir_fd):
        self.log.append(("unlink",path,dir_fd))
        if self.unlink_error:raise OSError("unlink")
        self.data.pop((dir_fd,path),None)
    def dupfd_cloexec(self,fd,minimum):
        self.log.append(("dup",fd,minimum)); candidate=minimum
        while candidate in self.open_fds: candidate += 1
        self.open_fds.add(candidate); self.stats[candidate]=self.stats.get(fd,self._st(candidate)); return candidate
    def list_fds(self):
        transient=999;return tuple(self.open_fds|{transient}),transient
    def get_status_flags(self,fd):return self.flags.get(fd,os.O_RDONLY)
    def hash_fd(self,fd,*,cap):raw=self.data.get(("fd",fd),b"");return __import__('hashlib').sha256(raw).hexdigest(),len(raw)
    def read_fd_at(self,fd,offset,size):return self.data.get(("fd",fd),b"")[offset:offset+size]
    def set_inheritable(self,fd,inheritable):self.log.append(("inherit",fd,inheritable));self.inheritable[fd]=inheritable
    def get_inheritable(self,fd):return self.inheritable.get(fd,False)
    def posix_spawn(self,executable,argv,env,file_actions):self.log.append(("spawn",executable,tuple(argv),tuple(file_actions)));return 77
    def drain_child(self,pid,stdout_fd,stderr_fd,*,cap,timeout_ms):self.log.append(("drain",pid,cap,timeout_ms));return 0,b'{}\n',b''


def test_syscall_marker_transaction_orders_create_write_file_fsync_and_parent_fsync():
    fake=FakeSyscalls();parent=50;fake.stats[parent]=fake._st(10,stat.S_IFDIR|0o700,2);fake.open_fds.add(parent)
    raw=supervisor.canonical_bytes(supervisor.expected_marker(activation()))
    supervisor.publish_marker(fake,parent,"marker.json",raw)
    names=[item[0] for item in fake.log]
    assert names.index("open") < names.index("write") < names.index("fsync")
    marker_fd=next(item[1] for item in fake.log if item[0]=="fchmod")
    assert names.count("fsync")==2 and ("fchmod",marker_fd,0o600) in fake.log


def test_syscall_durable_publish_links_before_parent_fsync(monkeypatch):
    fake=FakeSyscalls();raw=manifest_raw();fake.stats[35]=fake._st(35,stat.S_IFDIR|0o700,2);fake.data[(35,"pending")]=raw
    identity=supervisor.FileIdentity(7,9,stat.S_IFREG|0o600,2,len(raw),__import__('hashlib').sha256(raw).hexdigest())
    monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda *a,**k:(raw,identity))
    supervisor.durable_publish(fake,35,"pending","final",expected_raw=raw,activation=activation(),parent_identity=supervisor._identity(fake.stats[35]))
    assert [x[0] for x in fake.log][:2] == ["link","fsync"]


def test_syscall_same_inode_recovery_always_fsyncs_before_cleanup(monkeypatch):
    fake=FakeSyscalls();raw=manifest_raw();same=ident(3,nlink=2,sha=__import__('hashlib').sha256(raw).hexdigest());identity=supervisor.FileIdentity(7,3,stat.S_IFREG|0o600,2,len(raw),same.sha256)
    monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda *a,**k:(raw,identity))
    outcome=supervisor.recover_disk_transaction(fake,35,supervisor.Snapshot(ident(1),same,same,True),manifest_raw=raw,activation=activation(),parent_identity=(7,35,stat.S_IFDIR|0o700,2,0))
    assert outcome.plan.first_parent_fsync and outcome.residue=="none"
    assert fake.log[0]==("fsync",35)
    assert fake.log[1][0]=="unlink" and fake.log[2]==("fsync",35)


def test_syscall_pending_only_recovery_links_and_fsyncs_without_spawn(monkeypatch):
    fake=FakeSyscalls();raw=manifest_raw();monkeypatch.setattr(supervisor,"durable_publish",lambda *a,**k:fake.log.append(("durable",)))
    identity=supervisor.FileIdentity(7,3,stat.S_IFREG|0o600,2,len(raw),__import__('hashlib').sha256(raw).hexdigest());monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda *a,**k:(raw,identity))
    outcome=supervisor.recover_disk_transaction(fake,35,supervisor.Snapshot(ident(1),ident(2),None,True),manifest_raw=raw,activation=activation(),parent_identity=(7,35,stat.S_IFDIR|0o700,2,0))
    assert outcome.plan.link_pending and fake.log[0]==("durable",)
    assert not any(item[0]=="spawn" for item in fake.log)


def test_descriptor_staging_performs_real_dup_close_reserve_and_inheritability_calls(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=True)
    for item in items:fake.open_fds.add(item.source_fd);fake.stats[item.source_fd]=fake._st(item.source_fd,stat.S_IFDIR|0o700,2) if item.kind=="directory" else fake._st(item.source_fd,stat.S_IFIFO|0o600,1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    staged=supervisor.stage_descriptors(fake,items,recovery=True)
    assert staged==supervisor.RECOVERY_RESERVED
    assert len([x for x in fake.log if x[0]=="dup"])==8
    assert all(("inherit",target,False) in fake.log for target in supervisor.RECOVERY_RESERVED.values())


def test_child_supervision_is_bounded_and_marker_precedes_spawn(monkeypatch):
    fake=FakeSyscalls();marker_parent=34;manifest_parent=35
    for fd in (marker_parent,manifest_parent):fake.stats[fd]=fake._st(35,stat.S_IFDIR|0o700,2);fake.open_fds.add(fd)
    fake.drain_child=lambda *a,**k:(fake.log.append(("drain",)),(0,manifest_raw(),b''))[1]
    monkeypatch.setattr(supervisor,"reauthenticate_prelink",lambda *a,**k:ident(5))
    monkeypatch.setattr(supervisor,"durable_publish",lambda *a,**k:fake.log.append(("link","verified")))
    supervisor.execute_initial(fake,activation(),marker_parent_fd=marker_parent,manifest_parent_fd=manifest_parent,runtime_fd=13,launcher_fd=14,child_stdout_fd=32,child_stderr_fd=33,result_fd=40)
    names=[x[0] for x in fake.log]
    assert names.index("fsync") < names.index("spawn") < names.index("link")
    spawn_index=names.index("spawn");assert all(names.index("close",spawn_index+1)<names.index("drain") for _ in [0])
    actions=next(item[3] for item in fake.log if item[0]=="spawn")
    assert actions[:6]==tuple((os.POSIX_SPAWN_DUP2,source,target) for source,target in zip(range(10,16),range(6)))
    assert all((os.POSIX_SPAWN_CLOSE,fd) in actions for fd in range(10,16))
    assert all((os.POSIX_SPAWN_CLOSE,fd) in actions for fd in range(32,62))


def test_production_entry_is_dormant_without_filesystem_or_process_access(monkeypatch):
    assert supervisor.ACQUISITION_REQUEST_PATH is None
    assert supervisor.ACQUISITION_ACCEPTANCE_SHA256 is None
    assert supervisor.PRODUCTION_DESCRIPTOR_SPECS is None
    assert supervisor.PREFLIGHT_DESCRIPTOR_FDS is None
    assert supervisor.CHILD_ACTIVATION_HANDOFF_SHA256 is None
    assert supervisor.V9_ACTIVATION_DESCRIPTOR_FDS is None
    assert supervisor.V9_HANDOFF_DESCRIPTOR_FD is None


def test_spawn_failure_closes_all_child_slots_and_marker_evidence(monkeypatch):
    fake=FakeSyscalls()
    for fd in (*range(10,16),34,35,37):fake.open_fds.add(fd);fake.stats[fd]=fake._st(35,stat.S_IFDIR|0o700,2) if fd in {34,35} else fake._st(fd)
    monkeypatch.setattr(supervisor,"publish_marker",lambda *a,**k:None)
    monkeypatch.setattr(supervisor,"install_marker_evidence",lambda *a,**k:37)
    fake.posix_spawn=lambda *a,**k:(_ for _ in ()).throw(OSError("spawn"))
    with pytest.raises(OSError,match="spawn"):
        supervisor.execute_initial(fake,activation(),marker_parent_fd=34,manifest_parent_fd=35,runtime_fd=13,launcher_fd=14,child_stdout_fd=32,child_stderr_fd=33,result_fd=40)
    assert not (set(range(10,16))|{37}) & fake.open_fds


class ChildOps:
    def __init__(self,reads,statuses,times=None):self.reads={k:list(v) for k,v in reads.items()};self.statuses=list(statuses);self.t=0.0;self.log=[];self.times=times
    def now(self):return self.t
    def read_nonblocking(self,fd,size):return self.reads[fd].pop(0) if self.reads[fd] else None
    def wait(self,pid,*,nohang):
        self.log.append(("wait",nohang))
        if not nohang:return 137
        return self.statuses.pop(0) if self.statuses else None
    def signal(self,pid,signal_number):self.log.append(("signal",signal_number))
    def sleep(self,seconds):self.t+=seconds


def test_child_lifecycle_requires_both_eofs_and_exit_even_when_exit_is_early():
    ops=ChildOps({32:[b"abc",b""],33:[None,b""]},[0])
    assert supervisor.drain_child_lifecycle(ops,7,32,33,cap=10,timeout_ms=100)==(0,b"abc",b"")
    assert len([x for x in ops.log if x[0]=="wait"])>=1


def test_child_lifecycle_cap_overflow_fails_closed():
    ops=ChildOps({32:[b"abcd"],33:[b""]},[None]*200)
    with pytest.raises(supervisor.ProtocolError,match="cap"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=3,timeout_ms=100)
    assert ("signal",15) in ops.log and ("signal",9) in ops.log and ("wait",False) in ops.log


def test_child_lifecycle_uses_one_combined_stdout_stderr_budget():
    ops=ChildOps({32:[b"abc"],33:[b"x"]},[None]*200)
    with pytest.raises(supervisor.ProtocolError,match="cap"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=3,timeout_ms=100)
    assert ("signal",15) in ops.log and ("wait",False) in ops.log


def test_child_lifecycle_timeout_terms_kills_and_blocking_reaps():
    ops=ChildOps({32:[None]*20,33:[None]*20},[None]*200)
    with pytest.raises(supervisor.ProtocolError,match="timeout"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=10,timeout_ms=1)
    assert ("signal",15) in ops.log and ("signal",9) in ops.log and ("wait",False) in ops.log


def test_child_reap_race_exit_before_term_signals_nothing_and_reaps_once():
    ops=ChildOps({32:[b"abcd"],33:[b""]},[0])
    with pytest.raises(supervisor.ProtocolError,match="cap"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=3,timeout_ms=100)
    assert not any(item[0]=="signal" for item in ops.log)
    assert sum(item==("wait",True) for item in ops.log)==1


def test_child_reap_race_exit_between_term_and_wait_reaps_once():
    ops=ChildOps({32:[b"abcd"],33:[b""]},[None,0])
    with pytest.raises(supervisor.ProtocolError,match="cap"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=3,timeout_ms=100)
    assert ops.log.count(("signal",15))==1 and ops.log.count(("signal",9))==0
    assert sum(item[0]=="wait" for item in ops.log)==2


def test_child_read_error_enters_terminate_and_blocking_reap():
    class ReadErrorOps(ChildOps):
        def read_nonblocking(self,fd,size):raise OSError("read")
    ops=ReadErrorOps({32:[],33:[]},[None]*200)
    with pytest.raises(OSError,match="read"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=10,timeout_ms=100)
    assert ("signal",15) in ops.log and ("signal",9) in ops.log and ops.log.count(("wait",False))==1


def test_child_signal_error_still_performs_one_blocking_reap():
    class SignalErrorOps(ChildOps):
        def signal(self,pid,signal_number):self.log.append(("signal",signal_number));raise OSError("signal")
    ops=SignalErrorOps({32:[b"abcd"],33:[b""]},[None])
    with pytest.raises(OSError,match="signal"):
        supervisor.drain_child_lifecycle(ops,7,32,33,cap=3,timeout_ms=100)
    assert ops.log.count(("wait",False))==1


def test_manifest_validator_rejects_every_fixed_field_duplicate_noncanonical_and_entries():
    active=activation();raw=manifest_raw(active);assert supervisor.validate_manifest_bytes(raw,active)["run_id"]==active.run_id
    value=json.loads(raw)
    for key in ("artifact","acquisition_acceptance_sha256","run_id","python_version","python_executable_sha256","status"):
        changed=dict(value);changed[key]="x"
        with pytest.raises(supervisor.ProtocolError):supervisor.validate_manifest_bytes(supervisor.canonical_bytes(changed),active)
    with pytest.raises(supervisor.ProtocolError):supervisor.validate_manifest_bytes(raw.replace(b'{"acquisition',b'{"artifact":"x","artifact":"y","acquisition',1),active)
    changed=dict(value);changed["dependency_entries"]=[{"is_package":1,"loader_category":"namespace","module_name":"x","normalized_origin":"/tmp/x","origin_category":"stdlib","package_search_locations":[]}]
    with pytest.raises(supervisor.ProtocolError):supervisor.validate_manifest_bytes(supervisor.canonical_bytes(changed),active)


@pytest.mark.parametrize("name",["bad-name","also-bad!",".leading","trailing."])
def test_manifest_validator_applies_exact_module_name_grammar(name):
    active=activation();value=json.loads(manifest_raw(active));value["baseline_entries"]=[{"module_name":name,"origin_category":"builtin"}]
    with pytest.raises(supervisor.ProtocolError,match="baseline"):
        supervisor.validate_manifest_bytes(supervisor.canonical_bytes(value),active)


@pytest.mark.parametrize("path",[
    supervisor.STDLIB_ROOTS[0]+"//json.py",
    supervisor.STDLIB_ROOTS[0]+"/x/../json.py",
    supervisor.STDLIB_ROOTS[0]+"/json\\decoder.py",
])
def test_manifest_validator_rejects_alternate_path_spellings(path):
    active=activation();value=json.loads(manifest_raw(active));value["dependency_entries"]=[{"is_package":False,"loader_category":"source","module_name":"json","normalized_origin":path,"origin_category":"stdlib","package_search_locations":[]}]
    with pytest.raises(supervisor.ProtocolError,match="escapes"):
        supervisor.validate_manifest_bytes(supervisor.canonical_bytes(value),active)


def test_durable_commit_performs_no_fallible_check_after_first_parent_fsync():
    fake=FakeSyscalls();fake.stats[35]=fake._st(35,stat.S_IFDIR|0o700,2);fake.data[(35,"pending")]=manifest_raw()
    original=fake.fstat
    def fstat(fd):
        if fake.fsync_count:raise AssertionError("postcommit check")
        return original(fd)
    fake.fstat=fstat
    assert supervisor.durable_publish(fake,35,"pending","final",expected_raw=manifest_raw(),activation=activation(),parent_identity=supervisor._identity(original(35)))=="pending_same_inode"
    assert fake.log[-2:]==[("link","pending","final",35,35),("fsync",35)]


def test_descriptor_transition_has_two_exact_snapshots_cloexec_and_pipe_pairs(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=False)
    paired={"child_stdout_pipe_write":701,"parent_stdout_pipe_read":701,"child_stderr_pipe_write":702,"parent_stderr_pipe_read":702}
    for item in items:
        fake.open_fds.add(item.source_fd)
        inode=paired.get(item.logical_name,item.source_fd)
        mode=stat.S_IFIFO|0o600 if item.kind=="pipe" else (stat.S_IFDIR|0o700 if item.kind=="directory" else stat.S_IFREG|0o600)
        fake.stats[item.source_fd]=fake._st(inode,mode,2 if item.kind=="directory" else 1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    calls=[];original=fake.list_fds
    def listed():calls.append(tuple(sorted(fake.open_fds)));return original()
    fake.list_fds=listed
    staged=supervisor.stage_descriptors(fake,items,recovery=False)
    assert len(calls)==2 and set(calls[0])=={item.source_fd for item in items} and set(calls[1])==set(supervisor.INITIAL_RESERVED.values())
    assert all(fake.get_inheritable(fd) is False for fd in staged.values())
    assert not ({item.source_fd for item in items}|set(range(100,300))) & fake.open_fds


def test_descriptor_transition_rejects_crossed_pipe_endpoints(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=False)
    for item in items:
        fake.open_fds.add(item.source_fd);mode=stat.S_IFIFO|0o600 if item.kind=="pipe" else (stat.S_IFDIR|0o700 if item.kind=="directory" else (stat.S_IFCHR|0o600 if item.kind=="character" else stat.S_IFREG|0o600));fake.stats[item.source_fd]=fake._st(item.source_fd,mode,2 if item.kind=="directory" else 1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    with pytest.raises(supervisor.ProtocolError,match="paired"):
        supervisor.stage_descriptors(fake,items,recovery=False)


def test_descriptor_transition_rejects_inheritable_source(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=False)
    paired={"child_stdout_pipe_write":701,"parent_stdout_pipe_read":701,"child_stderr_pipe_write":702,"parent_stderr_pipe_read":702}
    for item in items:
        fake.open_fds.add(item.source_fd);inode=paired.get(item.logical_name,item.source_fd);mode=stat.S_IFIFO|0o600 if item.kind=="pipe" else (stat.S_IFDIR|0o700 if item.kind=="directory" else (stat.S_IFCHR|0o600 if item.kind=="character" else stat.S_IFREG|0o600));fake.stats[item.source_fd]=fake._st(inode,mode,2 if item.kind=="directory" else 1)
    fake.inheritable[items[0].source_fd]=True
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    with pytest.raises(supervisor.ProtocolError,match="inheritable"):
        supervisor.stage_descriptors(fake,items,recovery=False)


def test_descriptor_transition_rejects_shared_stdout_stderr_pipe(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=False);paired={name:701 for name in {"child_stdout_pipe_write","parent_stdout_pipe_read","child_stderr_pipe_write","parent_stderr_pipe_read"}}
    for item in items:
        fake.open_fds.add(item.source_fd);inode=paired.get(item.logical_name,item.source_fd);mode=stat.S_IFIFO|0o600 if item.kind=="pipe" else (stat.S_IFDIR|0o700 if item.kind=="directory" else (stat.S_IFCHR|0o600 if item.kind=="character" else stat.S_IFREG|0o600));fake.stats[item.source_fd]=fake._st(inode,mode,2 if item.kind=="directory" else 1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    with pytest.raises(supervisor.ProtocolError,match="distinct"):
        supervisor.stage_descriptors(fake,items,recovery=False)


def test_partial_target_failure_closes_every_created_reserved_fd(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=True)
    for item in items:fake.open_fds.add(item.source_fd);fake.stats[item.source_fd]=fake._st(item.source_fd,stat.S_IFDIR|0o700,2) if item.kind=="directory" else fake._st(item.source_fd,stat.S_IFIFO|0o600,1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    original=fake.fstat
    def fail_second(fd):
        if fd==35:raise OSError("injected target verification")
        return original(fd)
    fake.fstat=fail_second
    with pytest.raises(OSError):supervisor.stage_descriptors(fake,items,recovery=True)
    assert not (set(supervisor.RECOVERY_RESERVED.values()) & fake.open_fds)


def test_staged_parents_bind_to_exact_component_walked_identity(monkeypatch):
    fake=FakeSyscalls()
    for fd in (34,35,134,135):fake.stats[fd]=fake._st(900,stat.S_IFDIR|0o700,2);fake.open_fds.add(fd)
    walked=iter(((134,"marker"),(135,"pending")))
    monkeypatch.setattr(supervisor,"walk_absolute_parent",lambda *a,**k:next(walked))
    assert supervisor.bind_exact_governed_parents(fake,34,35)==supervisor._identity(fake.stats[34])
    fake.stats[35]=fake._st(901,stat.S_IFDIR|0o700,2)
    walked=iter(((134,"marker"),(135,"pending")))
    monkeypatch.setattr(supervisor,"walk_absolute_parent",lambda *a,**k:next(walked))
    with pytest.raises(supervisor.ProtocolError,match="exact component-walked"):
        supervisor.bind_exact_governed_parents(fake,34,35)
    assert ("close",134) in fake.log and ("close",135) in fake.log


@pytest.mark.parametrize("fresh_marker,fresh_manifest,stored",[(901,901,900),(900,901,900),(899,899,900)])
def test_prelink_fresh_walk_rejects_rename_replacement_and_old_inode(monkeypatch,fresh_marker,fresh_manifest,stored):
    fake=FakeSyscalls();active=activation();raw=manifest_raw(active);marker_raw=supervisor.canonical_bytes(supervisor.expected_marker(active))
    for fd,inode in ((34,900),(35,900),(134,fresh_marker),(135,fresh_manifest)):fake.stats[fd]=fake._st(inode,stat.S_IFDIR|0o700,2);fake.open_fds.add(fd)
    walked=iter(((134,"marker"),(135,"pending")));monkeypatch.setattr(supervisor,"walk_absolute_parent",lambda *a,**k:next(walked))
    monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda s,fd,name,**k:(marker_raw,ident(1)) if "consumed" in name else (raw,ident(2)))
    monkeypatch.setattr(supervisor,"validate_marker_bytes",lambda *a,**k:None);monkeypatch.setattr(supervisor,"validate_manifest_bytes",lambda *a,**k:None);monkeypatch.setattr(supervisor,"_require_absent",lambda *a,**k:None)
    expected={36:active.acquisition_acceptance_sha256,37:__import__('hashlib').sha256(marker_raw).hexdigest(),38:supervisor.PYTHON_EXECUTABLE_SHA256,39:active.bootstrap_implementation_hashes["services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"]}
    fake.hash_fd=lambda fd,cap:(expected[fd],1)
    with pytest.raises(supervisor.ProtocolError):
        supervisor.reauthenticate_prelink(fake,active,34,35,raw,(7,stored,stat.S_IFDIR|0o700,2,0))
    assert ("close",134) in fake.log and ("close",135) in fake.log


def test_prelink_fresh_walk_succeeds_only_for_retained_stored_identity(monkeypatch):
    fake=FakeSyscalls();active=activation();raw=manifest_raw(active);marker_raw=supervisor.canonical_bytes(supervisor.expected_marker(active))
    for fd in (34,35,134,135):fake.stats[fd]=fake._st(900,stat.S_IFDIR|0o700,2);fake.open_fds.add(fd)
    walked=iter(((134,"marker"),(135,"pending")));monkeypatch.setattr(supervisor,"walk_absolute_parent",lambda *a,**k:next(walked))
    monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda s,fd,name,**k:(marker_raw,ident(1)) if "consumed" in name else (raw,ident(2)))
    monkeypatch.setattr(supervisor,"validate_marker_bytes",lambda *a,**k:None);monkeypatch.setattr(supervisor,"validate_manifest_bytes",lambda *a,**k:None);monkeypatch.setattr(supervisor,"_require_absent",lambda *a,**k:None)
    expected={36:active.acquisition_acceptance_sha256,37:__import__('hashlib').sha256(marker_raw).hexdigest(),38:supervisor.PYTHON_EXECUTABLE_SHA256,39:active.bootstrap_implementation_hashes["services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"]};fake.hash_fd=lambda fd,cap:(expected[fd],1)
    supervisor.reauthenticate_prelink(fake,active,34,35,raw,supervisor._identity(fake.stats[34]))
    assert fake.log[-2:]==[("close",134),("close",135)]


def test_dispatch_uses_only_normalized_parent_descriptors(monkeypatch):
    active=activation();descriptors={"marker_parent_directory":34,"manifest_parent_directory":35,"consumed_marker":37,"result_output_pipe_write":40}
    seen={}
    monkeypatch.setattr(supervisor,"execute_recovery",lambda s,a,**kw:seen.update(kw))
    assert supervisor.production_dispatch(object(),active,descriptors,mode=supervisor.Mode.RECOVERY)=="recovery"
    assert seen=={"marker_parent_fd":34,"manifest_parent_fd":35,"result_fd":40}


def test_descriptor_role_declarations_reject_each_wrong_class():
    for item in specs(recovery=False):
        changed=supervisor.DescriptorSpec(item.logical_name,item.source_fd,"pipe" if item.kind!="pipe" else "regular",item.access,item.mode,item.nlink,item.size,item.sha256)
        values=specs(recovery=False);values[[x.logical_name for x in values].index(item.logical_name)]=changed
        with pytest.raises(supervisor.ProtocolError,match="role"):supervisor.normalize_descriptor_plan(values,recovery=False)


def test_transient_fd_is_the_only_extra_and_is_closed(monkeypatch):
    fake=FakeSyscalls();items=specs(recovery=True)
    for item in items:fake.open_fds.add(item.source_fd);fake.stats[item.source_fd]=fake._st(item.source_fd,stat.S_IFDIR|0o700,2) if item.kind=="directory" else fake._st(item.source_fd,stat.S_IFIFO|0o600,1)
    monkeypatch.setattr(supervisor,"authenticate_descriptor_role",lambda s,item,a:supervisor._identity(s.fstat(item.source_fd)))
    supervisor.stage_descriptors(fake,items,recovery=True)
    assert ("close",999) in fake.log


@pytest.mark.parametrize("failure,expected",[("unlink","pending_same_inode"),("second_fsync","cleanup_sync_uncertain"),(None,"none")])
def test_recovery_residue_is_measured_from_cleanup_outcome(monkeypatch,failure,expected):
    fake=FakeSyscalls();raw=manifest_raw();same=ident(3,nlink=2,sha=__import__('hashlib').sha256(raw).hexdigest());identity=supervisor.FileIdentity(7,3,stat.S_IFREG|0o600,2,len(raw),same.sha256)
    monkeypatch.setattr(supervisor,"read_authenticated_leaf",lambda *a,**k:(raw,identity))
    if failure=="unlink":fake.unlink_error=True
    if failure=="second_fsync":fake.fsync_error_after=2
    outcome=supervisor.recover_disk_transaction(fake,35,supervisor.Snapshot(ident(1),same,same,True),manifest_raw=raw,activation=activation(),parent_identity=(7,35,stat.S_IFDIR|0o700,2,0))
    assert outcome.residue==expected


def _preflight_documents(monkeypatch):
    hashes=activation().bootstrap_implementation_hashes;gov={"v26_effective_sha256":supervisor.V26_EFFECTIVE_SHA256,"v26_request_sha256":supervisor.V26_REQUEST_SHA256,"v26_review_sha256":supervisor.V26_REVIEW_SHA256,"v27_design_review_sha256":supervisor.V27_DESIGN_REVIEW_SHA256,"v27_effective_sha256":supervisor.V27_EFFECTIVE_SHA256,"v27_request_sha256":supervisor.V27_REQUEST_SHA256}
    impl={"artifact":"PMO1_phase_B_binding_publication_v27_manifest_bootstrap_implementation_independent_review","authority":{"artifact_creation":False,"implementation":False,"manifest_creation":False,"private_data_access":False,"review_only":True,"runtime_execution":False,"trades":False},"construction_owner_acceptance_sha256":"a"*64,"implementation_hashes":dict(hashes),"schema_version":"1.0","severity_counts":{"P0":0,"P1":0,"P2":0,"P3":0},"tests":[str(i) for i in range(16)],**gov,"verdict":"CLEAN_EXACT_HASH_V27_MANIFEST_BOOTSTRAP_IMPLEMENTATION_REVIEW"};impl_raw=supervisor.canonical_bytes(impl);impl_sha=__import__('hashlib').sha256(impl_raw).hexdigest();run_id=supervisor.compute_run_id(v27_design_review_sha256=supervisor.V27_DESIGN_REVIEW_SHA256,bootstrap_implementation_review_sha256=impl_sha)
    marker="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v27-stdlib-manifest-acquisition-consumed.json";manifest="services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v27-stdlib-dependency-manifest.json"
    request={"artifact":"PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_owner_decision_request","authority_requested":{"artifact_creation":True,"binding_publication":False,"implementation":False,"manifest_creation":True,"one_isolated_runtime_discovery_run":True,"private_data_access":False,"recovery_verification_continuation":True,"runtime_execution":True,"trades":False},"bootstrap_implementation_hashes":dict(hashes),"bootstrap_implementation_review_sha256":impl_sha,"consumed_marker_path":marker,"direct_allowlist":list(supervisor.DIRECT_ALLOWLIST),"fixed_runtime":{"executable_path":supervisor.RUNTIME_PATH,"executable_sha256":supervisor.PYTHON_EXECUTABLE_SHA256,"executable_size":52448,"python_version":supervisor.PYTHON_VERSION},"manifest_path":manifest,"result_output_contract":"owner supplies authenticated write-only anonymous pipe descriptor; supervisor normalizes it to parent-only slot40","run_id":run_id,"schema_version":"1.0","status":"owner_decision_required",**gov};request_raw=supervisor.canonical_bytes(request);request_sha=__import__('hashlib').sha256(request_raw).hexdigest()
    review={"artifact":"PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_request_independent_review","authority":{"artifact_creation":False,"binding_publication":False,"execution":False,"implementation":False,"private_data_access":False,"review_only":True,"runtime_execution":False,"trades":False},"bootstrap_implementation_hashes":dict(hashes),"bootstrap_implementation_review_sha256":impl_sha,"findings":[],"reviewed_request_sha256":request_sha,"run_id":run_id,"schema_version":"1.0","severity_counts":{"P0":0,"P1":0,"P2":0,"P3":0},**gov,"verdict":"CLEAN_EXACT_HASH_V27_MANIFEST_ACQUISITION_REQUEST_REVIEW"};review_raw=supervisor.canonical_bytes(review);review_sha=__import__('hashlib').sha256(review_raw).hexdigest()
    acceptance={"artifact":"PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_owner_acceptance","authority":{"artifact_creation":True,"binding_publication":False,"implementation":False,"manifest_creation":True,"one_isolated_runtime_discovery_run":True,"private_data_access":False,"recovery_verification_continuation":True,"runtime_execution":True,"trades":False},"bootstrap_implementation_hashes":dict(hashes),"bootstrap_implementation_review_sha256":impl_sha,"consumed_marker_path":marker,"request_review_sha256":review_sha,"request_sha256":request_sha,"run_id":run_id,"schema_version":"1.0","status":"accepted_for_one_initial_runtime_attempt_and_same_consumed_attempt_verification_recovery",**gov};acceptance_raw=supervisor.canonical_bytes(acceptance);acceptance_sha=__import__('hashlib').sha256(acceptance_raw).hexdigest()
    execution={"artifact":"PMO1_phase_B_binding_publication_v27_stdlib_manifest_acquisition_execution_activation","authority":{"one_attempt":True,"recovery_only_after_consumption":True,"runtime_execution":True,"trades":False},"acceptance_sha256":acceptance_sha,"implementation_hashes":dict(hashes),"implementation_review_sha256":impl_sha,"request_review_sha256":review_sha,"request_sha256":request_sha,"run_id":run_id,"schema_version":"1.0","status":"accepted_for_exactly_one_v27_manifest_acquisition_attempt"};execution_raw=supervisor.canonical_bytes(execution);execution_sha=__import__('hashlib').sha256(execution_raw).hexdigest()
    for name,value in [("BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256",impl_sha),("ACQUISITION_REQUEST_SHA256",request_sha),("ACQUISITION_REQUEST_REVIEW_SHA256",review_sha),("ACQUISITION_ACCEPTANCE_SHA256",acceptance_sha),("EXECUTION_ACTIVATION_SHA256",execution_sha)]:monkeypatch.setattr(supervisor,name,value)
    return {"implementation_review":supervisor.BoundArtifact(impl_raw,0o644,1,impl_sha),"request":supervisor.BoundArtifact(request_raw,0o644,1,request_sha),"request_review":supervisor.BoundArtifact(review_raw,0o644,1,review_sha),"acceptance":supervisor.BoundArtifact(acceptance_raw,0o600,1,acceptance_sha),"execution_activation":supervisor.BoundArtifact(execution_raw,0o600,1,execution_sha)}


def test_activation_preflight_exact_chain_and_mutation_fail_before_operations(monkeypatch):
    docs=_preflight_documents(monkeypatch);active=supervisor.activation_preflight(docs);assert len(active.run_id)==64
    for name in docs:
        changed=dict(docs);item=docs[name];changed[name]=supervisor.BoundArtifact(item.raw+b" ",item.mode,item.nlink,item.sha256)
        with pytest.raises(supervisor.ProtocolError):supervisor.activation_preflight(changed)


def _v9_descriptor_fake():
    fake = FakeSyscalls()
    for fd in supervisor.V9_DESCRIPTOR_FDS:
        raw = ("{\"fd\":%d}\n" % fd).encode("ascii") if fd != 61 else b"reviewed supervisor bytes"
        mode = 0o755 if fd == 61 else supervisor._descriptor_mode_for_fd(fd)
        fake.stats[fd] = fake._st(1000 + fd, stat.S_IFREG | mode, 1, len(raw))
        fake.data[("fd", fd)] = raw
        fake.open_fds.add(fd)
    return fake


def test_v9_activation_descriptor_metadata_accepts_only_exact_fixed_set():
    fake = _v9_descriptor_fake()
    mapping = {fd: fd for fd in supervisor.V9_DESCRIPTOR_FDS}
    evidence = supervisor.authenticate_v9_descriptor_metadata(fake, mapping)
    assert set(evidence) == set(range(50, 62))
    for missing in supervisor.V9_DESCRIPTOR_FDS:
        changed = dict(mapping); changed.pop(missing)
        with pytest.raises(supervisor.ProtocolError, match="set mismatch"):
            supervisor.authenticate_v9_descriptor_metadata(fake, changed)


@pytest.mark.parametrize("mutation", ["type", "access", "mode", "nlink", "size", "inheritable", "alias"])
def test_v9_activation_descriptor_observable_mutations_fail(mutation):
    fake = _v9_descriptor_fake(); mapping = {fd: fd for fd in supervisor.V9_DESCRIPTOR_FDS}; fd = 55
    current = fake.stats[fd]
    if mutation == "type": fake.stats[fd] = fake._st(1055, stat.S_IFDIR | 0o644, 2, current.st_size)
    elif mutation == "access": fake.flags[fd] = os.O_RDWR
    elif mutation == "mode": fake.stats[fd] = fake._st(1055, stat.S_IFREG | 0o600, 1, current.st_size)
    elif mutation == "nlink": fake.stats[fd] = fake._st(1055, stat.S_IFREG | 0o644, 2, current.st_size)
    elif mutation == "size": fake.stats[fd] = fake._st(1055, stat.S_IFREG | 0o644, 1, 0)
    elif mutation == "inheritable": fake.inheritable[fd] = True
    else: mapping[55] = mapping[54]
    with pytest.raises(supervisor.ProtocolError):
        supervisor.authenticate_v9_descriptor_metadata(fake, mapping)


def test_v9_content_addressed_supervisor_accepts_stable_same_bytes_on_distinct_inodes():
    digest = __import__("hashlib").sha256(b"reviewed supervisor bytes").hexdigest()
    observations = []
    for inode in (1061, 9061):
        fake = _v9_descriptor_fake()
        fake.stats[61] = fake._st(inode, stat.S_IFREG | 0o755, 1, len(b"reviewed supervisor bytes"))
        observations.append(supervisor.authenticate_content_addressed_supervisor(fake, 61, digest))
    assert observations[0].inode != observations[1].inode
    assert observations[0].sha256 == observations[1].sha256 == digest


def test_v9_content_addressed_supervisor_rejects_replacement_and_hash_mismatch():
    fake = _v9_descriptor_fake(); before = supervisor.V9DescriptorEvidence(61, 0o755, 7, 1061, 1, len(b"reviewed supervisor bytes"))
    fake.stats[61] = fake._st(2061, stat.S_IFREG | 0o755, 1, len(b"reviewed supervisor bytes"))
    with pytest.raises(supervisor.ProtocolError, match="changed"):
        supervisor.authenticate_content_addressed_supervisor(fake, 61, __import__("hashlib").sha256(b"reviewed supervisor bytes").hexdigest(), before)
    fake = _v9_descriptor_fake()
    with pytest.raises(supervisor.ProtocolError, match="hash"):
        supervisor.authenticate_content_addressed_supervisor(fake, 61, "0" * 64)


@pytest.mark.parametrize("first,second", [
    (supervisor.Snapshot(None, None, None), supervisor.Snapshot(None, None, None)),
    (marker_only(), marker_only()),
    (supervisor.Snapshot(ident(1), ident(2), None, True), supervisor.Snapshot(ident(1), ident(2), None, True)),
])
def test_v9_two_snapshot_classifier_is_topology_only(first, second):
    mode, _ = supervisor.classify_v9_read_only_snapshots(first, second)
    assert mode is (supervisor.Mode.INITIAL if first.marker is None else supervisor.Mode.RECOVERY)


def test_v9_two_snapshot_classifier_rejects_instability_before_handoff():
    with pytest.raises(supervisor.ProtocolError, match="changed"):
        supervisor.classify_v9_read_only_snapshots(supervisor.Snapshot(None, None, None), marker_only())


def test_v9_recovery_closes_activation_and_handoff_without_reading():
    closed = []
    mapping = {fd: 100 + fd for fd in range(50, 62)}
    result = supervisor.close_v9_activation_for_recovery(closed.append, mapping, 15)
    assert result == tuple(sorted({15, *mapping.values()}))
    assert closed == list(result)


@pytest.mark.parametrize("kwargs,expected", [
    ({"descriptor_error": True, "disk_error": True, "recovery": True}, "DORMANT_DESCRIPTOR_SET"),
    ({"disk_error": True, "recovery": True, "schema_error": True}, "DISK_CLASSIFICATION_CONFLICT"),
    ({"recovery": True, "schema_error": True, "handoff_error": True}, "RECOVERY_DISPATCH"),
    ({"schema_error": True, "cross_equality_error": True}, "CANONICAL_OR_SCHEMA_FAILURE"),
    ({"cross_equality_error": True, "handoff_error": True}, "HASH_OR_CROSS_EQUALITY_FAILURE"),
    ({"handoff_error": True, "precommit_error": True}, "HANDOFF_DESCRIPTOR_FAILURE"),
    ({"precommit_error": True}, "FRESH_PRECOMMIT_FAILURE"),
    ({}, "INHERITED_V27_STATE_MACHINE"),
])
def test_v9_failure_precedence_is_exact(kwargs, expected):
    assert supervisor.v9_failure_precedence(**kwargs) == expected


def test_v9_spawn_topology_is_exact_fd0_through_fd5_only():
    assert supervisor.CHILD_FILE_ACTIONS[:6] == tuple(("dup2", source, target) for source, target in zip(range(10, 16), range(6)))
    assert tuple(action for action in supervisor.CHILD_FILE_ACTIONS if action[0] == "close" and 10 <= action[1] <= 15) == tuple(("close", fd) for fd in range(10, 16))
    assert supervisor.normalize_descriptor_plan(specs(recovery=False), recovery=False)["child_inherited"] == (0, 1, 2, 3, 4, 5)


def test_v9_generation_marker_accepts_predecessor_only_v9_run_id():
    active = activation()
    v9 = supervisor.Activation(active.acquisition_acceptance_sha256, active.bootstrap_implementation_hashes, active.bootstrap_implementation_review_sha256, "9" * 64, "v9")
    assert supervisor.expected_marker(v9)["run_id"] == "9" * 64


def test_v9_main_missing_descriptor_set_is_dormant_before_disk_access(monkeypatch):
    class EmptySyscalls(FakeSyscalls):
        def fstat(self, fd): raise OSError("absent")
    monkeypatch.setattr(supervisor, "PosixSyscalls", EmptySyscalls)
    monkeypatch.setattr(supervisor, "authenticate_v9_unbound_disk_snapshot", lambda *a, **k: (_ for _ in ()).throw(AssertionError("disk accessed")))
    with pytest.raises(SystemExit, match="dormant"):
        supervisor.main()


def _v14_synthetic_coverage_request():
    entries = [
        {
            "execution_class": "PURE_SYNTHETIC",
            "family_id": f"V14_{index:02d}",
            "probe_id": f"probe_v14_{index:02d}",
            "subcases": [f"case_{index:02d}"],
            "test_id": f"test_v14_{index:02d}",
        }
        for index in range(1, 39)
    ]
    cases = [
        {
            "case_id": f"V14_SYNTH_{index:02d}",
            "execution_class": "PURE_SYNTHETIC",
            "expected_failure_code": "CANONICAL_SCHEMA",
            "expected_failure_order": 1,
            "family_id": f"V14_{index:02d}",
            "mutation_rule": "HASH_FLIP",
            "source_pointer": "/fd50/self_sha256",
            "target_pointers": ["/fd50/self_sha256"],
        }
        for index in range(1, 39)
    ]
    ids = [item["case_id"] for item in cases]
    manifest = {
        "entries": entries,
        "expanded_case_count": len(cases),
        "expanded_case_ids_sha256": __import__("hashlib").sha256(supervisor.canonical_bytes(ids)).hexdigest(),
        "expanded_cases": cases,
        "expanded_cases_sha256": __import__("hashlib").sha256(supervisor.canonical_bytes(cases)).hexdigest(),
        "mutation_rules": {"HASH_FLIP": "exact"},
        "schema": {},
        "summary": {"effective_case_count": 38},
    }
    return {
        "coverage_manifest": manifest,
        "effective_contract": {
            "failure_precedence": ["CANONICAL_SCHEMA"],
            "lineage_cross_equalities": {"pair_count": 336},
            "mutation_rules": {"HASH_FLIP": "exact"},
        },
    }


def test_v14_all_38_coverage_families_and_ledger_are_closed():
    result = supervisor.validate_v14_coverage_ledger(_v14_synthetic_coverage_request())
    assert result == {"families": 38, "expanded_cases": 38, "lineage_equalities": 336, "effective_cases": 38}


@pytest.mark.parametrize("family_id", [f"V14_{index:02d}" for index in range(1, 39)])
def test_v14_each_declared_family_has_one_closed_synthetic_realization(family_id):
    request = _v14_synthetic_coverage_request()
    entry = next(item for item in request["coverage_manifest"]["entries"] if item["family_id"] == family_id)
    members = [item for item in request["coverage_manifest"]["expanded_cases"] if item["family_id"] == family_id]
    assert len(members) == 1 and members[0]["execution_class"] == entry["execution_class"]


@pytest.mark.parametrize("mutation", ["family", "probe", "test", "class", "failure", "rule", "source", "target", "case_hash", "id_hash"])
def test_v14_coverage_ledger_rejects_each_closed_dimension(mutation):
    request = _v14_synthetic_coverage_request()
    manifest = request["coverage_manifest"]
    if mutation == "family": manifest["entries"][0]["family_id"] = "V14_99"
    elif mutation == "probe": manifest["entries"][1]["probe_id"] = manifest["entries"][0]["probe_id"]
    elif mutation == "test": manifest["entries"][1]["test_id"] = manifest["entries"][0]["test_id"]
    elif mutation == "class": manifest["expanded_cases"][0]["execution_class"] = "STATIC"
    elif mutation == "failure": manifest["expanded_cases"][0]["expected_failure_order"] = 2
    elif mutation == "rule": manifest["expanded_cases"][0]["mutation_rule"] = "UNKNOWN"
    elif mutation == "source": manifest["expanded_cases"][0]["source_pointer"] = "fd50"
    elif mutation == "target": manifest["expanded_cases"][0]["target_pointers"] = []
    elif mutation == "case_hash": manifest["expanded_cases_sha256"] = "0" * 64
    else: manifest["expanded_case_ids_sha256"] = "0" * 64
    if mutation not in {"case_hash", "id_hash"}:
        manifest["expanded_cases_sha256"] = __import__("hashlib").sha256(supervisor.canonical_bytes(manifest["expanded_cases"])).hexdigest()
    with pytest.raises(supervisor.ProtocolError):
        supervisor.validate_v14_coverage_ledger(request)


def test_v14_run_id_uses_exact_zero_normalized_fd54_preimage():
    fd54 = {"artifact": "synthetic", "run_id": "f" * 64, "self_sha256": "e" * 64}
    first = supervisor.compute_v14_run_id(
        design_request_sha256="1" * 64,
        design_review_sha256="2" * 64,
        construction_acceptance_sha256="3" * 64,
        implementation_review_sha256="4" * 64,
        fd54=fd54,
    )
    changed = dict(fd54); changed["run_id"] = "a" * 64; changed["self_sha256"] = "b" * 64
    assert first == supervisor.compute_v14_run_id(
        design_request_sha256="1" * 64,
        design_review_sha256="2" * 64,
        construction_acceptance_sha256="3" * 64,
        implementation_review_sha256="4" * 64,
        fd54=changed,
    )
    changed["artifact"] = "different"
    assert first != supervisor.compute_v14_run_id(
        design_request_sha256="1" * 64,
        design_review_sha256="2" * 64,
        construction_acceptance_sha256="3" * 64,
        implementation_review_sha256="4" * 64,
        fd54=changed,
    )


def test_v14_post_entry_invocation_is_exact_and_conditions_are_not_authority():
    flags = type("Flags", (), {"isolated": 1, "no_site": 1, "no_user_site": 1, "safe_path": True, "ignore_environment": 1})()
    identity = (1, 2, stat.S_IFREG | 0o755, 1, 123)
    supervisor.validate_v14_post_entry_invocation(orig_argv=["/dev/fd/3", "-I", "-S", "/dev/fd/61"], argv=["/dev/fd/61"], flags=flags, cwd="/", environment={}, runtime_identity=identity)
    for kwargs in ({"cwd": "/tmp"}, {"environment": {"X": "1"}}, {"argv": ["alternate"]}, {"orig_argv": ["python"]}):
        values = {"orig_argv": ["/dev/fd/3", "-I", "-S", "/dev/fd/61"], "argv": ["/dev/fd/61"], "flags": flags, "cwd": "/", "environment": {}, "runtime_identity": identity}
        values.update(kwargs)
        with pytest.raises(supervisor.ProtocolError): supervisor.validate_v14_post_entry_invocation(**values)


class _WrapperModel:
    def __init__(self):
        self.open = {0, 1, 2, *range(10, 23)}
        self.identity = {fd: (7, 1000 + fd, stat.S_IFREG | 0o600, 1, 10) for fd in self.open}
        self.identity[0] = (7, 1000, stat.S_IFCHR | 0o600, 1, 0)
        self.identity[1] = (7, 1001, stat.S_IFIFO | 0o600, 1, 0)
        self.identity[2] = (7, 1002, stat.S_IFIFO | 0o600, 1, 0)
        for fd, mode in zip(range(10, 23), (0o755, 0o644, 0o644, 0o644, 0o644, 0o644, 0o644, 0o600, 0o600, 0o644, 0o644, 0o600, 0o755)):
            self.identity[fd] = (7, 1000 + fd, stat.S_IFREG | mode, 1, 10)
        self.flags = {fd: os.O_RDONLY for fd in self.open}
        self.flags[1] = self.flags[2] = os.O_WRONLY
        self.inheritable = {fd: False for fd in self.open}
        self.closed = []
        self.actions = None

    def fstat(self, fd):
        if fd not in self.open: raise OSError(9, "closed")
        dev, ino, mode, nlink, size = self.identity[fd]
        return os.stat_result((mode, ino, dev, nlink, 0, 0, size, 0, 0, 0))

    def dupfd(self, source, minimum):
        assert minimum not in self.open
        self.open.add(minimum); self.identity[minimum] = self.identity[source]; self.inheritable[minimum] = False
        return minimum

    def dup2(self, source, target):
        self.open.add(target); self.identity[target] = self.identity[source]; self.inheritable[target] = False

    def close(self, fd):
        if fd not in self.open: raise OSError(9, "closed")
        self.open.remove(fd); self.closed.append(fd)

    def spawn(self, executable, argv, env, actions):
        self.actions = (executable, tuple(argv), dict(env), tuple(actions)); return 4242


def test_v14_owner_wrapper_exact_normalization_actions_and_cleanup():
    model = _WrapperModel()
    pid = supervisor._owner_wrapper_spawn_v14(
        fstat=model.fstat, getrlimit=lambda _: (256, 256), getcwd=lambda: "/", environ={},
        get_inheritable=lambda fd: model.inheritable[fd], get_status_flags=lambda fd: model.flags.get(fd, os.O_RDONLY), dupfd_cloexec=model.dupfd,
        dup2=model.dup2, set_inheritable=lambda fd, value: model.inheritable.__setitem__(fd, value),
        close=model.close, spawn=model.spawn,
    )
    assert pid == 4242 and model.open == {0, 1, 2, *range(10, 23)}
    executable, argv, env, actions = model.actions
    assert (executable, argv, env) == ("/dev/fd/3", ("/dev/fd/3", "-I", "-S", "/dev/fd/61"), {})
    assert actions[:13] == tuple((os.POSIX_SPAWN_DUP2, source, target) for source, target in zip(range(100, 113), (3, *range(50, 62))))


@pytest.mark.parametrize("fault", ["stdin_type", "stdout_access", "source_type", "source_mode", "source_access", "source_nlink", "source_size"])
def test_v14_owner_wrapper_rejects_observable_role_faults_before_normalization(fault):
    model = _WrapperModel()
    if fault == "stdin_type": model.identity[0] = (7, 1000, stat.S_IFREG | 0o600, 1, 0)
    elif fault == "stdout_access": model.flags[1] = os.O_RDONLY
    elif fault == "source_type": model.identity[11] = (7, 1011, stat.S_IFDIR | 0o644, 2, 10)
    elif fault == "source_mode": model.identity[11] = (7, 1011, stat.S_IFREG | 0o600, 1, 10)
    elif fault == "source_access": model.flags[11] = os.O_RDWR
    elif fault == "source_nlink": model.identity[11] = (7, 1011, stat.S_IFREG | 0o644, 2, 10)
    else: model.identity[11] = (7, 1011, stat.S_IFREG | 0o644, 1, supervisor.V14_DESCRIPTOR_CAP + 1)
    with pytest.raises(supervisor.ProtocolError, match="role"):
        supervisor._owner_wrapper_spawn_v14(
            fstat=model.fstat, getrlimit=lambda _: (256, 256), getcwd=lambda: "/", environ={},
            get_inheritable=lambda fd: model.inheritable[fd], get_status_flags=lambda fd: model.flags[fd],
            dupfd_cloexec=model.dupfd, dup2=model.dup2,
            set_inheritable=lambda fd, value: model.inheritable.__setitem__(fd, value), close=model.close, spawn=model.spawn,
        )
    assert not (set(range(100, 113)) | set(range(200, 213))) & model.open


@pytest.mark.parametrize("failure", ["cwd", "env", "limit", "inventory", "inheritable", "scratch", "spawn"])
def test_v14_owner_wrapper_all_partial_failures_close_created_descriptors(failure):
    model = _WrapperModel()
    if failure == "inventory": model.open.add(99); model.identity[99] = (7, 99, stat.S_IFREG | 0o600, 1, 1); model.inheritable[99] = False
    if failure == "inheritable": model.inheritable[10] = True
    def dupfd(source, minimum):
        value = model.dupfd(source, minimum)
        if failure == "scratch" and minimum == 202:
            model.open.remove(202)
            model.open.add(250)
            model.identity[250] = model.identity.pop(202)
            model.inheritable[250] = model.inheritable.pop(202)
            return 250
        return value
    def spawn(*args):
        if failure == "spawn": raise OSError("spawn")
        return model.spawn(*args)
    with pytest.raises((supervisor.ProtocolError, OSError)):
        supervisor._owner_wrapper_spawn_v14(
            fstat=model.fstat, getrlimit=lambda _: (255, 255) if failure == "limit" else (256, 256),
            getcwd=lambda: "/tmp" if failure == "cwd" else "/", environ={"X": "1"} if failure == "env" else {},
            get_inheritable=lambda fd: model.inheritable[fd], get_status_flags=lambda fd: model.flags.get(fd, os.O_RDONLY), dupfd_cloexec=dupfd, dup2=model.dup2,
            set_inheritable=lambda fd, value: model.inheritable.__setitem__(fd, value), close=model.close, spawn=spawn,
        )
    assert not (set(range(100, 113)) | set(range(200, 213))) & model.open


def test_v14_permanent_authority_constants_remain_literal_none():
    tree = __import__("ast").parse(PATH.read_text())
    expected = set(supervisor.__dict__["__builtins__"] and (
        "ACQUISITION_REQUEST_PATH", "ACQUISITION_REQUEST_SHA256", "ACQUISITION_REQUEST_REVIEW_PATH",
        "ACQUISITION_REQUEST_REVIEW_SHA256", "ACQUISITION_ACCEPTANCE_PATH", "ACQUISITION_ACCEPTANCE_SHA256",
        "EXECUTION_ACTIVATION_SHA256", "BOOTSTRAP_IMPLEMENTATION_HASHES", "BOOTSTRAP_IMPLEMENTATION_REVIEW_SHA256",
        "ACQUISITION_RUN_ID", "PRODUCTION_DESCRIPTOR_SPECS", "PREFLIGHT_DESCRIPTOR_FDS",
        "CHILD_ACTIVATION_HANDOFF_SHA256", "V9_ACTIVATION_DESCRIPTOR_FDS", "V9_HANDOFF_DESCRIPTOR_FD",
    ))
    assignments = {node.targets[0].id: node.value for node in tree.body if isinstance(node, __import__("ast").Assign) and len(node.targets) == 1 and isinstance(node.targets[0], __import__("ast").Name)}
    assert all(isinstance(assignments[name], __import__("ast").Constant) and assignments[name].value is None for name in expected)


V16_REQUEST_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-design-v16-owner-decision-request.json"
V16_PYTHON = str((Path(__file__).parents[1] / ".venv" / "bin" / "python").resolve())
_V16_REQUEST = None
_V16_ACTUAL_COLLECTED = ()


@pytest.fixture(autouse=True)
def _record_exact_v16_execution(request):
    global _V16_ACTUAL_COLLECTED
    if not _V16_ACTUAL_COLLECTED:
        _V16_ACTUAL_COLLECTED = tuple(
            item.name for item in request.session.items
            if item.name.startswith("test_v16_") and "[" not in item.name
        )
        if os.environ.get("PMO1_V16_RECEIPT_CHILD") != "1": supervisor.reset_v16_execution_registry()
    yield


def _v16_request():
    global _V16_REQUEST
    if _V16_REQUEST is None:
        _V16_REQUEST = supervisor.validate_v16_design_request(V16_REQUEST_PATH.read_bytes())
    return _V16_REQUEST


def _v16_assert_probe(name, expected):
    result = getattr(supervisor, name)(_v16_request())
    entry = next(item for item in _v16_request()["coverage_manifest"]["entries"] if item["probe_id"] == name)
    assert len(result) == len(entry["subcases"]) == expected
    return result


def _v16_assert_result(result, name, expected):
    entry = next(item for item in _v16_request()["coverage_manifest"]["entries"] if item["probe_id"] == name)
    assert len(result) == len(entry["subcases"]) == expected
    return result


def _v16_launcher_handoff(launcher_bytes=b"synthetic-v16-launcher"):
    def ref(mode, path, digit): return {"mode": mode, "path": path, "sha256": digit * 64}
    paths = launcher.V9_IMPLEMENTATION_PATHS
    document = {
        "acquisition_acceptance": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-manifest-acquisition-v16-owner-acceptance.json", "1"),
        "acquisition_request": ref("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request.json", "2"),
        "acquisition_review": ref("0644", "docs/fund/PMO1-phase-B-binding-publication-v28-manifest-acquisition-v16-owner-decision-request-independent-review.json", "3"),
        "artifact": "PMO1_PHASE_B_BINDING_PUBLICATION_V28_CHILD_ACTIVATION_HANDOFF_V16",
        "authority": {key: False for key in ("allocation", "deployment", "handoff_creation", "manifest_acquisition_one_attempt", "marker_creation", "network", "orders", "phase_c", "private_data_access", "runtime_execution", "trades")},
        "creation_authority": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-child-activation-handoff-creation-v16-owner-acceptance.json", "4"),
        "execution_activation": ref("0600", "services/api/.fund-account-truth/pilot_project_owner_personal_fund/pmo1-phase-b-binding-publication-v28-execution-activation-v16.json", "5"),
        "implementation_hashes": {path: hashlib.sha256(launcher_bytes).hexdigest() if index == 0 else str(index + 5) * 64 for index, path in enumerate(paths)},
        "lineage": dict(launcher.V16_LINEAGE), "run_id": "a" * 64, "schema_version": 1,
        "self_sha256": "0" * 64, "status": "HANDOFF_EVIDENCE_NO_RUN_AUTHORITY",
    }
    document["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(document)).hexdigest()
    return document, launcher_bytes


def _v16_launcher_behavior(family_id, subcase):
    document, launcher_bytes = _v16_launcher_handoff()
    raw = launcher.canonical_bytes(document)
    identity = (7, 11, stat.S_IFREG | 0o755, 1, len(launcher_bytes))
    expected_hashes = dict(document["implementation_hashes"])
    events = []
    if family_id == "V16_10":
        if subcase == "failure_no_discovery":
            broken = raw[:-2] + b"x\n"
            with pytest.raises(launcher.ManifestKernelError):
                launcher.validate_v16_launcher_binding(broken, launcher_bytes=launcher_bytes, pre_identity=identity, post_identity=identity, expected_implementation_hashes=expected_hashes, event_sink=events)
            assert "self_hash_terminal" not in events and all("discovery" not in item for item in events)
        else:
            launcher.validate_v16_launcher_binding(raw, launcher_bytes=launcher_bytes, pre_identity=identity, post_identity=identity, expected_implementation_hashes=expected_hashes, event_sink=events)
            expected = ["launcher_metadata_before_handoff", "bounded_read_before_parse", "canonical_parse_before_schema", "closed_schema_before_binding", "implementation_and_lineage_binding", "self_hash_terminal"]
            assert events == expected
    else:
        before = identity; after = identity; supplied = launcher_bytes
        if subcase == "fd4_type": before = after = (7, 11, stat.S_IFDIR | 0o755, 1, len(launcher_bytes))
        elif subcase == "fd4_mode": before = after = (7, 11, stat.S_IFREG | 0o700, 1, len(launcher_bytes))
        elif subcase == "fd4_nlink": before = after = (7, 11, stat.S_IFREG | 0o755, 2, len(launcher_bytes))
        elif subcase == "fd4_size": before = after = (7, 11, stat.S_IFREG | 0o755, 1, len(launcher_bytes) + 1)
        elif subcase == "fd4_replace": after = (7, 12, stat.S_IFREG | 0o755, 1, len(launcher_bytes))
        elif subcase == "fd4_hash": supplied = launcher_bytes + b"changed"
        else:
            key = {
                "clean_review": launcher.V9_IMPLEMENTATION_PATHS[1], "launcher_hash": launcher.V9_IMPLEMENTATION_PATHS[0],
                "supervisor_hash": launcher.V9_IMPLEMENTATION_PATHS[1], "launcher_test_hash": launcher.V9_IMPLEMENTATION_PATHS[2],
                "supervisor_test_hash": launcher.V9_IMPLEMENTATION_PATHS[3],
            }[subcase]
            document["implementation_hashes"][key] = "0" * 64
            document["self_sha256"] = "0" * 64
            document["self_sha256"] = hashlib.sha256(launcher.canonical_bytes(document)).hexdigest()
            raw = launcher.canonical_bytes(document)
        with pytest.raises(launcher.ManifestKernelError):
            launcher.validate_v16_launcher_binding(raw, launcher_bytes=supplied, pre_identity=before, post_identity=after, expected_implementation_hashes=expected_hashes, event_sink=events)
    return {"case": subcase, "concrete": True, "outcome": ("reject" if family_id == "V16_11" or subcase == "failure_no_discovery" else "accept")}


def _v16_walk_adapter(model, fault=None):
    next_fd = [230]
    component_count = [0]
    def openat(path, flags, dir_fd):
        if fault == "symlink" and component_count[0] == 2:
            raise OSError(40, "symlink rejected")
        fd = next_fd[0]; next_fd[0] += 1; component_count[0] += 1
        model.open.add(fd); model.inheritable[fd] = False; model.flags[fd] = os.O_RDONLY
        terminal = path == Path(supervisor.RUNTIME_PATH).name
        model.identity[fd] = model.identity[10] if terminal else (17, 5000 + fd, stat.S_IFDIR | 0o755, 2, 0)
        if fault == "terminal_substitution" and terminal:
            model.identity[fd] = (99, 9999, stat.S_IFREG | 0o755, 1, model.identity[10][4])
        return fd
    original_fstat = model.fstat
    calls = {"parent": 0}
    def fstat(fd):
        value = original_fstat(fd)
        if fault == "parent_mutation" and fd >= 230 and stat.S_ISDIR(value.st_mode):
            calls["parent"] += 1
            if calls["parent"] == 2:
                dev, ino, mode, nlink, size = model.identity[fd]
                model.identity[fd] = (dev, ino + 1, mode, nlink, size)
                value = original_fstat(fd)
        return value
    return openat, fstat


def _v16_contained_spawn(tmp_path, mode):
    script = tmp_path / ("child_" + mode + ".py")
    script.write_text(
        "import os,sys\n"
        "targets=(3,*range(50,62))\n"
        "before={fd:(os.fstat(fd).st_size,os.get_inheritable(fd)) for fd in targets}\n"
        "for fd in range(50,62):os.set_inheritable(fd,False)\n"
        "code='import os,sys;sys.exit(1 if any(_open(fd) for fd in range(50,62)) else 0)'\n"
        "code='import os,sys\\ndef _open(fd):\\n try: os.fstat(fd); return True\\n except OSError: return False\\nsys.exit(1 if any(_open(fd) for fd in range(50,62)) else 0)'\n"
        "pid=os.posix_spawn(sys.executable,[sys.executable,'-I','-S','-c',code],{})\n"
        "_,status=os.waitpid(pid,0)\n"
        "payload=('OK|'+str(len(before))+'|'+str(all(v[1] for v in before.values()))+'|'+str(os.waitstatus_to_exitcode(status))+'\\n').encode('ascii')\n"
        "os.write(1,payload)\n",
        encoding="ascii",
    )
    sources = []
    private = []
    read_end = write_end = None
    try:
        for index in range(13):
            item = tmp_path / f"fd_{index}.bin"
            item.write_bytes((f"synthetic-{mode}-{index}\n").encode("ascii"))
            fd = os.open(item, os.O_RDONLY | os.O_CLOEXEC)
            private_fd = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 100 + index)
            os.close(fd)
            sources.append(private_fd)
            private.append(private_fd)
        read_end, write_end = os.pipe()
        os.set_inheritable(read_end, False); os.set_inheritable(write_end, False)
        actions = [(os.POSIX_SPAWN_DUP2, source, target) for source, target in zip(sources, (3, *range(50, 62)))]
        actions.append((os.POSIX_SPAWN_DUP2, write_end, 1))
        actions.extend((os.POSIX_SPAWN_CLOSE, fd) for fd in (*sources, read_end, write_end))
        pid = os.posix_spawn(V16_PYTHON, [V16_PYTHON, "-I", "-S", str(script)], {}, file_actions=actions)
        os.close(write_end); write_end = None
        output = bytearray()
        while True:
            chunk = os.read(read_end, 4096)
            if not chunk: break
            output.extend(chunk)
        _, status = os.waitpid(pid, 0)
        assert os.waitstatus_to_exitcode(status) == 0
        assert bytes(output) == b"OK|13|True|0\n"
        return {"mode": mode, "interpreter": V16_PYTHON, "realpath_exact": V16_PYTHON == supervisor.RUNTIME_PATH, "exit_code": 0, "private_or_governed": False}
    finally:
        for fd in private:
            try: os.close(fd)
            except OSError: pass
        for fd in (read_end, write_end):
            if fd is not None:
                try: os.close(fd)
                except OSError: pass


def _v16_nested_terminal_session(tmp_path, mode):
    tmp_path.mkdir(parents=True, exist_ok=True)
    test_ids = list(supervisor.v16_evidence_sets(_v16_request())["collected_test_ids"])
    selected = test_ids[:1] if mode == "incomplete" else test_ids
    node_ids = [str(Path(__file__).resolve()) + "::" + name for name in selected]
    if mode == "nonzero": node_ids.append(str(Path(__file__).resolve()) + "::missing_v16_node")
    receipt_path = tmp_path / "receipt.json"
    plugin_path = tmp_path / "v16_receipt_plugin.py"
    plugin_path.write_text(textwrap.dedent(r'''
        import os
        from pathlib import Path

        STATE = None
        MODULE = None
        FINISH_CALLBACK = None
        AUDIT = {"direct_behaviors":0,"expanded_mutations":0,"lineage_cases":0,"contained_os_probes":0}

        def pytest_collection_finish(session):
            global STATE, MODULE, FINISH_CALLBACK
            manifest_items = [item for item in session.items if item.name.startswith("test_v16_")]
            if not manifest_items:
                return
            MODULE = manifest_items[0].module
            STATE = MODULE.supervisor.V16ReceiptSession(MODULE._v16_request())
            recompute_root = Path(os.environ["PMO1_V16_RECEIPT_PATH"]).parent / "recompute"
            recompute_root.mkdir(mode=0o700)
            def contained(mode):
                target = recompute_root / mode; target.mkdir(mode=0o700)
                return MODULE._v16_contained_spawn(target, mode)
            def spy(kind, event_id): AUDIT.__setitem__(kind, AUDIT[kind] + 1)
            FINISH_CALLBACK = MODULE.supervisor.install_v16_receipt_session(STATE, MODULE._v16_request(), MODULE._v16_launcher_behavior, contained, spy)
            fault = os.environ.get("PMO1_V16_RECEIPT_FAULT", "clean")
            if fault in {"missing_behavior", "empty_os"}:
                original = MODULE.supervisor._record_v16_receipt_event
                dropped = {"value": False}
                def filtered(family_id, kind, event_id, payload):
                    if not dropped["value"] and ((fault == "missing_behavior" and kind == "direct") or (fault == "empty_os" and kind == "os")):
                        dropped["value"] = True
                        return
                    return original(family_id, kind, event_id, payload)
                MODULE.supervisor._record_v16_receipt_event = filtered

        def pytest_runtest_setup(item):
            if STATE is None or not item.name.startswith("test_v16_"):
                return
            STATE._pytest_begin_node(item.name)
            mode = os.environ.get("PMO1_V16_RECEIPT_FAULT", "clean")
            if item.name == "test_v16_01_fd0_fd5_topology":
                if mode == "wrong_node": STATE._append_from_context("V16_02", "direct", "forged", {"forged": True})
                if mode in {"failure", "skip", "xfail"}: item.session.shouldstop = "contained negative receipt outcome"
                if mode == "failure": MODULE.pytest.fail("contained receipt failure")
                if mode == "skip": MODULE.pytest.skip("contained receipt skip")
                if mode == "xfail": MODULE.pytest.xfail("contained receipt xfail")

        def pytest_runtest_logreport(report):
            if STATE is not None:
                STATE._pytest_capture_report(report.nodeid.rsplit("::", 1)[-1], report.when, report.outcome, getattr(report, "wasxfail", None))

        def pytest_runtest_teardown(item):
            if STATE is not None and item.name.startswith("test_v16_"):
                STATE._pytest_end_node(item.name)

        def pytest_sessionfinish(session, exitstatus):
            if STATE is None:
                return
            try:
                receipt, audit = FINISH_CALLBACK(int(exitstatus))
            except MODULE.supervisor.ProtocolError as exc:
                print("V16_RECEIPT_REJECT=" + str(exc))
                if any(AUDIT.values()): print("V16_RECOMPUTE_AUDIT=" + MODULE.json.dumps(AUDIT, sort_keys=True, separators=(",", ":")))
                return
            Path(os.environ["PMO1_V16_RECEIPT_PATH"]).write_bytes(MODULE.supervisor.canonical_bytes(receipt))
            print("V16_RECOMPUTE_AUDIT=" + MODULE.json.dumps(audit, sort_keys=True, separators=(",", ":")))
    ''').lstrip(), encoding="ascii")
    environment = {
        "PMO1_V16_RECEIPT_CHILD": "1", "PMO1_V16_RECEIPT_PATH": str(receipt_path),
        "PMO1_V16_RECEIPT_FAULT": mode,
        "PYTHONPATH": str(tmp_path) + os.pathsep + str(Path(__file__).parents[1] / ".venv" / "lib" / "python3.12" / "site-packages"),
    }
    completed = subprocess.run(
        [V16_PYTHON, "-m", "pytest", "-q", "-s", "-p", "v16_receipt_plugin", *node_ids], cwd="/", env=environment,
        capture_output=True, text=True, timeout=120, check=False,
    )
    marker = "V16_RECOMPUTE_AUDIT="
    audits = [json.loads(line.split(marker, 1)[1]) for line in completed.stdout.splitlines() if marker in line]
    return completed, (json.loads(receipt_path.read_bytes()) if receipt_path.exists() else None), (audits[0] if len(audits) == 1 else None)


def test_v16_01_fd0_fd5_topology(): assert _v16_assert_result(supervisor.probe_v16_fd0_fd5_topology(_v16_request()), "probe_v16_fd0_fd5_topology", 7)
def test_v16_02_handoff_descriptor_matrix(): assert _v16_assert_result(supervisor.probe_v16_handoff_descriptor(_v16_request()), "probe_v16_handoff_descriptor", 17)
def test_v16_03_collision_normalization(): assert _v16_assert_result(supervisor.probe_v16_normalization(_v16_request()), "probe_v16_normalization", 13)


def test_v16_04_child_file_actions(monkeypatch):
    assert _v16_assert_result(supervisor.probe_v16_child_actions(_v16_request()), "probe_v16_child_actions", 12)
    model = _WrapperModel()
    runtime = b"synthetic-v16-runtime"
    model.identity[10] = (7, 1010, stat.S_IFREG | 0o755, 1, len(runtime))
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SIZE", len(runtime))
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SHA256", hashlib.sha256(runtime).hexdigest())
    monkeypatch.setattr(supervisor, "V16_DESCRIPTOR_CAP", 1_048_576)
    openat, walked_fstat = _v16_walk_adapter(model)
    preads = []
    def pread(fd, size, offset):
        preads.append((fd, size, offset))
        return runtime[offset:offset + size] if fd == 10 else b"x" * size
    pid = supervisor._owner_wrapper_spawn_v16(
        fstat=walked_fstat, stat_path=lambda path: model.fstat(0) if path == "/dev/null" else model.fstat(10), openat=openat,
        pread=pread,
        getrlimit=lambda _: (256, 256), getcwd=lambda: "/", environ={},
        get_inheritable=lambda fd: model.inheritable[fd], get_status_flags=lambda fd: model.flags.get(fd, os.O_RDONLY),
        dupfd_cloexec=model.dupfd, dup2=model.dup2,
        set_inheritable=lambda fd, value: model.inheritable.__setitem__(fd, value), close=model.close, spawn=model.spawn,
    )
    assert pid == 4242 and model.actions[0] == supervisor.RUNTIME_PATH
    assert model.actions[1] == (supervisor.RUNTIME_PATH, "-I", "-S", "/dev/fd/61")
    assert sum(size for fd, size, _ in preads if fd == 10) == 2 * len(runtime)


def test_v16_05_read_only_classification(): assert _v16_assert_result(supervisor.probe_v16_classification_order(_v16_request()), "probe_v16_classification_order", 7)
def test_v16_06_handoff_substitution(): assert _v16_assert_result(supervisor.probe_v16_handoff_substitution(_v16_request()), "probe_v16_handoff_substitution", 9)
def test_v16_07_canonical_parser(): assert _v16_assert_result(supervisor.probe_v16_canonical_parser(_v16_request()), "probe_v16_canonical_parser", 15)
def test_v16_08_normalized_self_hash(): assert _v16_assert_result(supervisor.probe_v16_self_hash(_v16_request()), "probe_v16_self_hash", 6)
def test_v16_09_complete_cross_equalities(): assert _v16_assert_result(supervisor.probe_v16_cross_equalities(_v16_request()), "probe_v16_cross_equalities", 3)
def test_v16_10_launcher_fd5_order(): assert _v16_assert_result(supervisor.probe_v16_launcher_order(_v16_request(), _v16_launcher_behavior), "probe_v16_launcher_order", 4)
def test_v16_11_launcher_fd4_binding(): assert _v16_assert_result(supervisor.probe_v16_launcher_binding(_v16_request(), _v16_launcher_behavior), "probe_v16_launcher_binding", 11)
def test_v16_12_no_alternate_activation(): assert _v16_assert_result(supervisor.probe_v16_no_fallback(_v16_request()), "probe_v16_no_fallback", 10)
def test_v16_13_slot15_lifecycle(): assert _v16_assert_result(supervisor.probe_v16_slot15_lifecycle(_v16_request()), "probe_v16_slot15_lifecycle", 10)
def test_v16_14_child_fd5_lifecycle(): assert _v16_assert_result(supervisor.probe_v16_fd5_lifecycle(_v16_request()), "probe_v16_fd5_lifecycle", 3)
def test_v16_15_fresh_recovery_conflict(): assert _v16_assert_result(supervisor.probe_v16_branch_gate(_v16_request()), "probe_v16_branch_gate", 5)


def test_v16_16_literal_none_dormancy():
    assert _v16_assert_result(supervisor.probe_v16_none_constants(_v16_request()), "probe_v16_none_constants", 5)
    tree = __import__("ast").parse(PATH.read_text())
    assignments = {node.targets[0].id: node.value for node in tree.body if isinstance(node, __import__("ast").Assign) and len(node.targets) == 1 and isinstance(node.targets[0], __import__("ast").Name)}
    for name in ("ACQUISITION_REQUEST_PATH", "ACQUISITION_REQUEST_SHA256", "EXECUTION_ACTIVATION_SHA256", "ACQUISITION_RUN_ID", "PRODUCTION_DESCRIPTOR_SPECS", "PREFLIGHT_DESCRIPTOR_FDS", "CHILD_ACTIVATION_HANDOFF_SHA256"):
        assert isinstance(assignments[name], __import__("ast").Constant) and assignments[name].value is None


def test_v16_17_synthetic_only_guard(): assert _v16_assert_result(supervisor.probe_v16_synthetic_guard(_v16_request()), "probe_v16_synthetic_guard", 7)
def test_v16_18_classification_matrix(): assert _v16_assert_result(supervisor.probe_v16_topology_matrix(_v16_request()), "probe_v16_topology_matrix", 14)
def test_v16_19_review_path_closure(): assert _v16_assert_result(supervisor.probe_v16_review_path(_v16_request()), "probe_v16_review_path", 12)
def test_v16_20_complete_descriptor_chain(): assert _v16_assert_result(supervisor.probe_v16_fd50_fd60_chain(_v16_request()), "probe_v16_fd50_fd60_chain", 5)
def test_v16_21_wrapper_trust_boundary(monkeypatch):
    assert _v16_assert_result(supervisor.probe_v16_trust_boundary(_v16_request()), "probe_v16_trust_boundary", 4)
    runtime = b"runtime-path-walk"
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SIZE", len(runtime))
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SHA256", hashlib.sha256(runtime).hexdigest())
    for fault in ("symlink", "terminal_substitution", "parent_mutation", "post_hash_mutation"):
        model = _WrapperModel(); model.identity[10] = (7, 1010, stat.S_IFREG | 0o755, 1, len(runtime))
        openat, walked_fstat = _v16_walk_adapter(model, None if fault == "post_hash_mutation" else fault)
        reads = [0]
        def pread(fd, size, offset):
            if fd == 10 and offset == 0: reads[0] += 1
            value = runtime if reads[0] < 2 or fault != "post_hash_mutation" else b"changed-runtime!!"
            return value[offset:offset + size]
        with pytest.raises((supervisor.ProtocolError, OSError)):
            supervisor._owner_wrapper_spawn_v16(
                fstat=walked_fstat, stat_path=lambda path: model.fstat(0) if path == "/dev/null" else model.fstat(10), openat=openat,
                pread=pread, getrlimit=lambda _: (256, 256), getcwd=lambda: "/", environ={},
                get_inheritable=lambda fd: model.inheritable[fd], get_status_flags=lambda fd: model.flags.get(fd, os.O_RDONLY),
                dupfd_cloexec=model.dupfd, dup2=model.dup2,
                set_inheritable=lambda fd, value: model.inheritable.__setitem__(fd, value), close=model.close, spawn=model.spawn,
            )


def test_v16_22_real_os_one_exec_inheritance(tmp_path):
    assert supervisor.probe_v16_one_exec_inheritance(_v16_request(), lambda mode: _v16_contained_spawn(tmp_path, mode))


def test_v16_23_post_entry_cloexec_transition(tmp_path):
    assert supervisor.probe_v16_post_entry_cloexec(_v16_request(), lambda mode: _v16_contained_spawn(tmp_path, mode))


def test_v16_24_fd61_bounded_auth(): assert _v16_assert_result(supervisor.probe_v16_fd61_cap(_v16_request()), "probe_v16_fd61_cap", 9)
def test_v16_25_fd61_local_evidence(): assert _v16_assert_result(supervisor.probe_v16_fd61_evidence_model(_v16_request()), "probe_v16_fd61_evidence_model", 4)


def test_v16_26_invocation_conditions(monkeypatch):
    assert _v16_assert_result(supervisor.probe_v16_invocation_conditions(_v16_request()), "probe_v16_invocation_conditions", 23)
    raw = b"synthetic-runtime-v16"
    mode = stat.S_IFREG | 0o755
    info = os.stat_result((mode, 7, 8, 1, 0, 0, len(raw), 0, 0, 0))
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SIZE", len(raw))
    monkeypatch.setattr(supervisor, "V16_RUNTIME_SHA256", hashlib.sha256(raw).hexdigest())
    flags = type("Flags", (), {"isolated": 1, "no_site": 1, "no_user_site": 1, "safe_path": True, "ignore_environment": 1})()
    supervisor.validate_v16_post_entry_runtime(
        orig_argv=[supervisor.RUNTIME_PATH, "-I", "-S", "/dev/fd/61"], argv=["/dev/fd/61"], flags=flags,
        cwd="/", environment={}, runtime_fd=3, fstat=lambda fd: info, stat_path=lambda path: info,
        get_status_flags=lambda fd: os.O_RDONLY, pread=lambda fd, size, offset: raw[offset:offset + size],
        version_info=(3, 12, 13), version="3.12.13 synthetic",
    )


def test_v16_27_fd54_preimage(): assert _v16_assert_result(supervisor.probe_v16_fd54_preimage(_v16_request()), "probe_v16_fd54_preimage", 8)
def test_v16_28_run_id_formula(): assert _v16_assert_result(supervisor.probe_v16_run_id(_v16_request()), "probe_v16_run_id", 19)
def test_v16_29_acyclic_order(): assert _v16_assert_result(supervisor.probe_v16_construction_order(_v16_request()), "probe_v16_construction_order", 6)
def test_v16_30_failure_precedence(): assert _v16_assert_result(supervisor.probe_v16_failure_precedence(_v16_request()), "probe_v16_failure_precedence", 10)
def test_v16_31_authority_bits(): assert _v16_assert_result(supervisor.probe_v16_authority_bits(_v16_request()), "probe_v16_authority_bits", 1)
def test_v16_32_fd61_equivalence(): assert _v16_assert_result(supervisor.probe_v16_fd61_equivalence(_v16_request()), "probe_v16_fd61_equivalence", 9)
def test_v16_33_fd50_fd61_cleanup(): assert _v16_assert_result(supervisor.probe_v16_activation_cleanup(_v16_request()), "probe_v16_activation_cleanup", 11)
def test_v16_34_effective_contract_closure(): assert _v16_assert_result(supervisor.probe_v16_schema_preservation(_v16_request()), "probe_v16_schema_preservation", 9)
def test_v16_35_predecessor_evidence_only(): assert _v16_assert_result(supervisor.probe_v16_predecessor_evidence(_v16_request()), "probe_v16_predecessor_evidence", 10)
def test_v16_36_lineage_mutation(): assert _v16_assert_result(supervisor.probe_v16_lineage(_v16_request()), "probe_v16_lineage", 3)


def test_v16_37_os_test_containment(tmp_path):
    assert supervisor.probe_v16_os_containment(_v16_request(), lambda mode: _v16_contained_spawn(tmp_path, mode))


def test_v16_38_coverage_accounting(tmp_path):
    assert _v16_assert_result(supervisor.probe_v16_coverage_accounting(_v16_request()), "probe_v16_coverage_accounting", 17)
    sets = supervisor.v16_evidence_sets(_v16_request())
    assert {name: (len(values), supervisor._v16_sorted_set_hash(values)) for name, values in sets.items()} == {
        "collected_test_ids": (38, "a264819826b5cc618c4ecdcaabb8b3939a78004a639a40541972bab23f538f08"),
        "direct_subcase_ids": (346, "64bbcc64e3d1fe53f508965e68248299d0e538847f4498cc156b744f93978371"),
        "expanded_case_ids": (1177, "ccc5da5582444091d765f66082f8a4ab1f77916e68dfe43c781e1c069480a52f"),
        "lineage_pair_ids": (444, "d0f4f121d7e5a2ce2c5fc663605e1502d2e6bfc0829c6d83e57e3eeeaff51e50"),
    }
    assert set(_V16_ACTUAL_COLLECTED) == set(sets["collected_test_ids"]) and len(_V16_ACTUAL_COLLECTED) == 38
    traces = supervisor.V16_EXECUTION_REGISTRY["direct_subcase_traces"]
    assert len(traces) == 346
    assert len({trace["input_sha256"] for trace in traces.values()}) == 346
    assert all(set(trace) == {"input", "input_sha256", "fixed_expected", "observed", "helper_model", "failure_code", "failure_order"} for trace in traces.values())
    assert all(trace["helper_model"] and trace["observed"] == trace["fixed_expected"] for trace in traces.values())
    assert all(trace["helper_model"] not in {"generic", "label", "contract_index", "SPECIFIC_ASSERTION_PASSED"} for trace in traces.values())
    assert "exercise_" not in PATH.read_text(encoding="ascii")
    fresh = traces["V16_05#001:fresh_two_snapshots"]
    assert fresh["observed"] == {"outcome": "pass", "classification": "fresh", "disk_mutated": False}
    assert fresh["input"]["first"] == fresh["input"]["second"] == {"marker": None, "pending": None, "final": None}
    assert traces["V16_03#008:cleanup_success"]["input"]["remaining"] == []
    assert len(traces["V16_03#009:cleanup_failure"]["input"]["remaining"]) == 1
    assert "scratch_collision" in "|".join(traces["V16_03#005:scratch_collision"]["input"]["log"])
    assert "rdev substitution" in "|".join(traces["V16_03#011:fd0_exact_devnull_rdev"]["input"]["log"])
    assert "snapshot changed" in "|".join(traces["V16_03#013:single_snapshot_stability"]["input"]["log"])
    fd5_valid = traces["V16_14#001:close_after_valid_read"]["input"]
    fd5_invalid = traces["V16_14#002:close_after_invalid_read"]["input"]
    fd5_reuse = traces["V16_14#003:reuse_cannot_mutate_retained_bytes"]["input"]
    assert fd5_valid["close_count"] == 1 and fd5_valid["rejected"] is False and fd5_valid["retained_sha256"]
    assert fd5_invalid["close_count"] == 1 and fd5_invalid["rejected"] is True and fd5_invalid["retained_sha256"] is None
    assert fd5_reuse["close_count"] == 1 and fd5_reuse["retained_sha256"] != fd5_reuse["reused_sha256"]
    assert traces["V16_33#001:dormant"]["input"]["events"] == ["dormant_no_action"]
    assert "two_snapshot_conflict" in traces["V16_33#002:conflict"]["input"]["events"]
    assert "disk_recovery_only" in traces["V16_33#003:recovery"]["input"]["events"]
    assert "duplicate_close_rejected" in traces["V16_33#010:exactly_once"]["input"]["events"]
    assert "activation_fds_excluded_from_child" in traces["V16_33#011:never_child_inherited"]["input"]["events"]
    lifecycle_prefixes = {
        "setup_failure": [], "validation_failure": ["setup"], "normalization_failure": ["setup", "validation"],
        "file_action_failure": ["setup", "validation", "normalization"],
        "spawn_failure": ["setup", "validation", "normalization", "file_action"],
        "timeout": ["setup", "validation", "normalization", "file_action", "spawn"],
        "signal": ["setup", "validation", "normalization", "file_action", "spawn", "timeout"],
        "reap": ["setup", "validation", "normalization", "file_action", "spawn", "timeout", "signal"],
        "output_failure": ["setup", "validation", "normalization", "file_action", "spawn", "timeout", "signal", "reap"],
    }
    for case_id, expected_prefix in lifecycle_prefixes.items():
        trace = next(value for key, value in traces.items() if key.startswith("V16_13#") and key.endswith(":" + case_id))
        assert trace["input"]["events"][:-2] == expected_prefix and trace["input"]["events"][-2:] == ["fault:" + trace["input"]["fault_stage"], "cleanup"]
    for subcase_id, trace in traces.items():
        if subcase_id.startswith(("V16_04#", "V16_13#", "V16_14#", "V16_15#", "V16_33#")):
            assert trace["input"]["remaining"] == [] and set(trace["input"]["created"]) == set(trace["input"]["closed"])
        if subcase_id.startswith("V16_26#"):
            if subcase_id.endswith(":conditions_not_authority"):
                assert trace["input"]["rejected"] is False and trace["input"]["authority_unchanged"] is True
            else:
                assert trace["input"]["rejected"] is True and trace["input"]["error"]
        if subcase_id.startswith(("V16_21#", "V16_25#")):
            assert trace["input"]["ast_call_count"] > 0 and len(trace["input"]["source_sha256"]) == 64
    with pytest.raises(supervisor.ProtocolError, match="fixed oracle mismatch"):
        supervisor._v16_direct_trace(
            _v16_request(), "V16_01", "fd0_devnull", 1,
            helper_model="adversarial_corruption", behavior_input={"fault": "corrupt_observed"},
            observed={"outcome": "pass", "role": [0, "regular", "write_only"]},
        )
    if os.environ.get("PMO1_V16_RECEIPT_CHILD") == "1":
        return
    completed, receipt, recompute_audit = _v16_nested_terminal_session(tmp_path / "success", "success")
    assert completed.returncode == 0 and receipt is not None, completed.stdout + completed.stderr
    global _V38_REAL_INHERITED_RECEIPT
    _V38_REAL_INHERITED_RECEIPT = receipt
    assert recompute_audit == {"direct_behaviors":346, "expanded_mutations":1177, "lineage_cases":444, "contained_os_probes":3}
    for mode in ("failure", "skip", "xfail", "incomplete", "nonzero", "wrong_node", "missing_behavior", "empty_os"):
        case_dir = tmp_path / mode
        case_dir.mkdir()
        _, rejected, rejected_audit = _v16_nested_terminal_session(case_dir, mode)
        assert rejected is None
        if mode in {"missing_behavior", "empty_os"}:
            assert rejected_audit == {"direct_behaviors":346, "expanded_mutations":1177, "lineage_cases":444, "contained_os_probes":3}
        else:
            assert rejected_audit is None
    assert not hasattr(supervisor, "build_v16_implementation_review_execution_receipt")
    wrong = supervisor.V16ReceiptSession(_v16_request())
    assert not hasattr(wrong, "registry") and not hasattr(wrong, "reports") and not hasattr(wrong, "finish") and not hasattr(wrong, "active_node") and not hasattr(wrong, "_issue_pytest_finish_capability")
    with pytest.raises(AttributeError): wrong.registry = {}
    with pytest.raises(supervisor.ProtocolError, match="capability"):
        wrong._append_from_context("V16_01", "direct", "fabricated", {"forged": True})
    wrong._pytest_begin_node("test_v16_01_fd0_fd5_topology")
    with pytest.raises(supervisor.ProtocolError, match="family"):
        wrong._append_from_context("V16_02", "direct", "fabricated", {"forged": True})
    wrong._append_from_context("V16_01", "direct", "replay", {"first": True})
    with pytest.raises(supervisor.ProtocolError, match="replay"):
        wrong._append_from_context("V16_01", "direct", "replay", {"first": True})
    wrong._pytest_end_node("test_v16_01_fd0_fd5_topology")
    with pytest.raises(supervisor.ProtocolError, match="finish capability"):
        wrong._pytest_sessionfinish(object(), 0, lambda: (_ for _ in ()).throw(AssertionError("must not recompute")))
    assert len(receipt) == 16
    exact = _v16_request()["coverage_manifest"]["evidence_set_hashes"]
    actual_registry_sets = {
        "collected_test_ids": tuple(_V16_ACTUAL_COLLECTED),
        "direct_subcase_ids": tuple(supervisor.V16_EXECUTION_REGISTRY["direct_subcase_ids"]),
        "expanded_case_ids": tuple(supervisor.V16_EXECUTION_REGISTRY["expanded_case_ids"]),
        "lineage_pair_ids": tuple(supervisor.V16_EXECUTION_REGISTRY["lineage_pair_ids"]),
    }
    for field, name in {
        "collected_test_ids_sorted_unique_ascii_json_array_lf_sha256": "collected_test_ids",
        "direct_subcase_ids_sorted_unique_ascii_json_array_lf_sha256": "direct_subcase_ids",
        "expanded_case_ids_sorted_unique_ascii_json_array_lf_sha256": "expanded_case_ids",
        "lineage_pair_ids_sorted_unique_ascii_json_array_lf_sha256": "lineage_pair_ids",
    }.items():
        assert receipt[field] == exact[name]["expected_sha256"] == supervisor._v16_sorted_set_hash(actual_registry_sets[name])
    assert receipt["collected_exact_test_ids"] == 38
    assert receipt["executed_direct_subcases"] == 346
    assert receipt["executed_expanded_case_ids"] == 1177
    assert receipt["executed_lineage_pair_ids"] == 444
    assert receipt["skipped"] == receipt["xfailed"] == 0
    assert all(item["realpath_exact"] and not item["private_or_governed"] for item in receipt["temporary_os_family_receipts"].values())
    assert set(supervisor.V16_EXECUTION_REGISTRY["direct_subcase_traces"]) == set(actual_registry_sets["direct_subcase_ids"])
    assert receipt["expanded_failure_histogram"] == {"CANONICAL_SCHEMA": 683, "CROSS_EQUALITY_RUN_ID": 38, "LINEAGE_MISMATCH": 456}
    assert str(Path(__file__).resolve()) in receipt["pytest_command"] and "test_v16_38_coverage_accounting" in receipt["pytest_command"]
    cases = {item["case_id"]: item for item in _v16_request()["coverage_manifest"]["expanded_cases"]}
    assert set(supervisor.V16_EXECUTION_REGISTRY["case_stage_traces"]) == set(cases)
    assert all(
        trace == tuple(range(1, cases[case_id]["expected_failure_order"] + 1))
        for case_id, trace in supervisor.V16_EXECUTION_REGISTRY["case_stage_traces"].items()
    )


V34_REQUEST_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-design-v34-owner-decision-request.json"
V34_REVIEW_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-design-v34-owner-decision-request-independent-review.json"


def _v34_request():
    raw = V34_REQUEST_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == supervisor.V34_DESIGN_REQUEST_SHA256
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and raw.isascii()
    return json.loads(raw)


def _v34_probe(test_id):
    result = supervisor.run_v34_probe(_v34_request(), test_id)
    assert result["passed"] is True and result["test_id"] == test_id
    assert all(trace["no_later_stage"] and trace["stage_trace"][-1] == trace["failure_order"] for trace in result["traces"].values())
    return result


def test_v34_01_fd50_exact_self_schema():
    assert _v34_probe("test_v34_01_fd50_exact_self_schema")["case_count"] == 9


def test_v34_02_catalog_generation_paths():
    assert _v34_probe("test_v34_02_catalog_generation_paths")["case_count"] == 15


def test_v34_03_unique_terminal_fd53():
    assert _v34_probe("test_v34_03_unique_terminal_fd53")["case_count"] == 7


def test_v34_04_failed_review_evidence():
    assert _v34_probe("test_v34_04_failed_review_evidence")["case_count"] == 12


def test_v34_05_final_v16_hash_mode_binding():
    request = _v34_request()
    assert _v34_probe("test_v34_05_final_v16_hash_mode_binding")["case_count"] == 8
    expected = request["effective_contract"]["v34_evidence_binding"]["predecessor"]["v16"]["v16_final_reviewed_files"]
    actual = {
        "services/api/scripts/run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "9fcaf7c65179cb64f8de7c35b9549408ee555f6187204e102f3e15d32a81604a",
        "services/api/scripts/supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "595158cc33a681be839a6bd872afab6b164c97e75a7153f94e1b2a9c5c30412b",
        "services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "d136846b545387853ff301978947c953f79b6eef0902c12bf84be20e2f2c5d53",
        "services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py": "0b1c20c1599e76ad3f17112de0c904158f0a4f4838ade8512d1fc097ff45606c",
    }
    assert {path: value["sha256"] for path, value in expected.items()} == actual


def test_v34_06_terminal_clean_predecessor():
    assert _v34_probe("test_v34_06_terminal_clean_predecessor")["case_count"] == 5


def test_v34_07_preserved_v16_coverage():
    request = _v34_request()
    assert _v34_probe("test_v34_07_preserved_v16_coverage")["case_count"] == 7
    assert hashlib.sha256(supervisor.canonical_bytes(request["coverage_manifest"])).hexdigest() == supervisor.V34_COVERAGE_MANIFEST_SHA256


def test_v34_08_delta_contract_registry():
    result = _v34_probe("test_v34_08_delta_contract_registry")
    request = _v34_request()
    assert result["case_count"] == 7
    assert hashlib.sha256(supervisor.canonical_bytes(request["v34_delta_coverage"])).hexdigest() == supervisor.V34_DELTA_COVERAGE_SHA256


def test_v34_09_fd53_closed_schema():
    assert _v34_probe("test_v34_09_fd53_closed_schema")["case_count"] == 9
    constructed = supervisor.construct_v34_prospective_fd53(_v34_request())
    assert len(constructed["fd53"]["v34_completed_delta_result_records"]["records"]) == 102
    assert constructed["completed_records_sha256"] == "a92e8f4e56c5a5565630ab9f3e1546e21fb7df94bc738b754ed2685ed760249e"


def test_v34_10_run_id_domain():
    assert _v34_probe("test_v34_10_run_id_domain")["case_count"] == 7
    request = _v34_request()
    vector = request["effective_contract"]["run_id_contract"]["synthetic_vector"]
    inputs = vector["inputs"]
    assert supervisor.compute_v34_run_id(
        design_request_sha256=inputs["v34_design_request_sha256"],
        design_review_sha256=inputs["v34_design_review_sha256"],
        construction_acceptance_sha256=inputs["construction_acceptance_sha256"],
        implementation_review_sha256=inputs["implementation_review_sha256"],
        acquisition_request_preimage_sha256=vector["fd54_preimage_sha256"],
    ) == vector["expected_run_id"]


def test_v34_11_fd54_terminal_gate():
    assert _v34_probe("test_v34_11_fd54_terminal_gate")["case_count"] == 5
    request = _v34_request()
    mutated = json.loads(json.dumps(request["normalized_witness_baseline"]))
    mutated["fd54"]["authority_requested"]["manifest_acquisition_one_attempt"] = True
    with pytest.raises(supervisor.V34ValidationFailure) as captured:
        supervisor.validate_v34_fd54_gate(mutated, request)
    assert (captured.value.code, captured.value.order) == ("CANONICAL_SCHEMA", 8)


def test_v34_12_integrated_execution_receipt():
    assert hashlib.sha256(V34_REVIEW_PATH.read_bytes()).hexdigest() == supervisor.V34_DESIGN_REVIEW_SHA256
    result = _v34_probe("test_v34_12_integrated_execution_receipt")
    request = _v34_request()
    all_traces = supervisor.replay_v34_delta_cases(request)
    assert result["case_count"] == 11 and len(all_traces) == 102
    histogram = {name: sum(trace["failure_code"] == name for trace in all_traces.values()) for name in ("CANONICAL_SCHEMA", "CROSS_EQUALITY_RUN_ID", "LINEAGE_MISMATCH")}
    assert histogram == {"CANONICAL_SCHEMA": 46, "CROSS_EQUALITY_RUN_ID": 8, "LINEAGE_MISMATCH": 48}
    assert hashlib.sha256(supervisor.canonical_bytes(request["delta_case_result_record_templates"])).hexdigest() == supervisor.V34_TEMPLATE_COMMITMENT_SHA256
    prospective = supervisor.construct_v34_prospective_fd53(request)
    assert supervisor.validate_v34_integrated_receipts(prospective["fd53"], request)
    exact_v34_names = sorted(name for name, value in globals().items() if name.startswith("test_v34_") and callable(value))
    assert exact_v34_names == sorted(request["v34_delta_coverage"]["test_ids"])
    inherited_names = sorted(name for name, value in globals().items() if name.startswith("test_v16_") and callable(value))
    assert inherited_names == sorted(entry["test_id"] for entry in request["coverage_manifest"]["entries"])


V38_REQUEST_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-design-v38-owner-decision-request.json"
V38_REVIEW_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-design-v38-owner-decision-request-independent-review.json"
V38_ACCEPTANCE_PATH = Path(__file__).parents[3] / "docs" / "fund" / "PMO1-phase-B-binding-publication-v28-child-activation-handoff-v38-construction-owner-acceptance.json"
_V38_REAL_INHERITED_RECEIPT = None


def _v38_request():
    raw = V38_REQUEST_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == supervisor.V38_DESIGN_REQUEST_SHA256
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1 and raw.isascii()
    request = json.loads(raw)
    assert hashlib.sha256(supervisor.canonical_bytes(request["effective_contract"])).hexdigest() == supervisor.V38_EFFECTIVE_CONTRACT_SHA256
    return request


def _v38_context():
    request = _v38_request()
    specs = request["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["authenticated_constructor_inputs"]
    documents = {spec["descriptor_slot"]: (Path(__file__).parents[3] / spec["path"]).read_bytes() for spec in specs.values()}
    modes = {spec["descriptor_slot"]: spec["mode"] for spec in specs.values()}
    authenticated = supervisor.authenticate_v38_constructor_inputs(documents, modes, request)
    fixture = request["effective_contract"]["v38_evidence_binding"]["v38_remediation_contract"]["session_final_receipt"]["exact_fixture"]
    inherited = _V38_REAL_INHERITED_RECEIPT
    if inherited is None:
        inherited = {
            "collected_exact_test_ids": 38, "executed_direct_subcases": 346, "executed_expanded_case_ids": 1177, "executed_lineage_pair_ids": 444,
            "collected_test_ids_sorted_unique_ascii_json_array_lf_sha256": "a264819826b5cc618c4ecdcaabb8b3939a78004a639a40541972bab23f538f08",
            "direct_subcase_ids_sorted_unique_ascii_json_array_lf_sha256": "64bbcc64e3d1fe53f508965e68248299d0e538847f4498cc156b744f93978371",
            "expanded_case_ids_sorted_unique_ascii_json_array_lf_sha256": "ccc5da5582444091d765f66082f8a4ab1f77916e68dfe43c781e1c069480a52f",
            "lineage_pair_ids_sorted_unique_ascii_json_array_lf_sha256": "d0f4f121d7e5a2ce2c5fc663605e1502d2e6bfc0829c6d83e57e3eeeaff51e50",
            "expanded_failure_histogram": {"CANONICAL_SCHEMA": 683, "CROSS_EQUALITY_RUN_ID": 38, "LINEAGE_MISMATCH": 456},
            "temporary_os_family_receipts": {family: {"mode": mode, "interpreter": supervisor.RUNTIME_PATH, "realpath_exact": True, "exit_code": 0, "private_or_governed": False} for family, mode in {"V16_22": "inheritance", "V16_23": "cloexec", "V16_37": "containment"}.items()},
            "coverage_manifest_sha256": supervisor.V38_COVERAGE_MANIFEST_SHA256, "effective_contract_sha256": request["effective_contract_sha256"],
            "pytest_command": "services/api/.venv/bin/python -m pytest -q test_v16_38_coverage_accounting", "pytest_exit_code": 0, "skipped": 0, "xfailed": 0,
        }
    receipt = supervisor.build_v38_session_final_receipt(request, pytest_command=fixture["pytest_command"], pytest_exit_code=0, skipped=0, xfailed=0, os_receipts=fixture["temporary_os_family_receipts"], session_finished=True, inherited_v16_receipt=inherited)
    paths = [Path(__file__).parents[1] / "scripts" / "run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py", Path(__file__).parents[1] / "scripts" / "supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py", Path(__file__).parents[1] / "tests" / "test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py", Path(__file__).parents[1] / "tests" / "test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"]
    implementation_hashes = {str(path.relative_to(Path(__file__).parents[3])): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    return request, authenticated, receipt, implementation_hashes


def _v38_probe(test_id):
    request, authenticated, receipt, implementation_hashes = _v38_context()
    result = supervisor.run_v38_probe(request, test_id, authenticated_refs=authenticated, session_receipt=receipt, implementation_hashes=implementation_hashes)
    assert result["passed"] is True and result["test_id"] == test_id
    assert all(trace["no_later_stage"] and trace["stage_trace"][-1] == trace["failure_order"] for trace in result["traces"].values())
    return result


def _v38_expected_count(test_id):
    entries = _v38_request()["effective_contract"]["v38_evidence_binding"]["delta_test_contract"]["delta_case_registry"]["entries"]
    return len(next(entry for entry in entries if entry["test_id"] == test_id)["cases"])


def test_v38_01_fd50_exact_self_schema():
    test_id = "test_v38_01_fd50_exact_self_schema"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_02_catalog_generation_paths():
    test_id = "test_v38_02_catalog_generation_paths"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_03_unique_terminal_fd53():
    test_id = "test_v38_03_unique_terminal_fd53"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_04_failed_review_evidence():
    test_id = "test_v38_04_failed_review_evidence"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_05_final_v16_hash_mode_binding():
    test_id = "test_v38_05_final_v16_hash_mode_binding"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_06_terminal_clean_predecessor():
    test_id = "test_v38_06_terminal_clean_predecessor"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_07_preserved_v16_coverage():
    test_id = "test_v38_07_preserved_v16_coverage"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_08_delta_contract_registry():
    test_id = "test_v38_08_delta_contract_registry"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_09_fd53_closed_schema():
    test_id = "test_v38_09_fd53_closed_schema"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)
    request, authenticated, receipt, implementation_hashes = _v38_context()
    prospective = supervisor.construct_v38_prospective_fd53(request, authenticated_refs=authenticated, session_receipt=receipt, implementation_hashes=implementation_hashes)
    assert len(prospective["fd53"]["v38_completed_delta_result_records"]["records"]) == 130
    assert supervisor.validate_v38_terminal_review(prospective["fd53"], request, authenticated_refs=authenticated, implementation_hashes=implementation_hashes)


def test_v38_10_run_id_domain():
    test_id = "test_v38_10_run_id_domain"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)
    request = _v38_request()
    contract = request["effective_contract"]["run_id_contract"]
    vector = contract["synthetic_vector"]
    values = dict(vector["inputs"])
    values["acquisition_request_preimage_sha256"] = vector["fd54_preimage_sha256"]
    assert supervisor.compute_v38_run_id(request, values) == vector["expected_run_id"]
    assert contract["formula_order_reconstruction"]["reconstructed_domain_ascii"] == vector["domain_ascii"]


def test_v38_11_fd54_terminal_gate():
    test_id = "test_v38_11_fd54_terminal_gate"
    assert _v38_probe(test_id)["case_count"] == _v38_expected_count(test_id)


def test_v38_12_integrated_execution_receipt():
    test_id = "test_v38_12_integrated_execution_receipt"
    assert hashlib.sha256(V38_REVIEW_PATH.read_bytes()).hexdigest() == supervisor.V38_DESIGN_REVIEW_SHA256
    assert hashlib.sha256(V38_ACCEPTANCE_PATH.read_bytes()).hexdigest() == supervisor.V38_CONSTRUCTION_ACCEPTANCE_SHA256
    result = _v38_probe(test_id)
    request, authenticated, receipt, implementation_hashes = _v38_context()
    traces = supervisor.replay_v38_delta_cases(request, authenticated_refs=authenticated, session_receipt=receipt, implementation_hashes=implementation_hashes)
    assert result["case_count"] == _v38_expected_count(test_id) and len(traces) == 130
    histogram = {name: sum(trace["failure_code"] == name for trace in traces.values()) for name in ("CANONICAL_SCHEMA", "CROSS_EQUALITY_RUN_ID", "LINEAGE_MISMATCH")}
    assert histogram == {"CANONICAL_SCHEMA": 67, "CROSS_EQUALITY_RUN_ID": 9, "LINEAGE_MISMATCH": 54}
    assert sum(trace["validator"] == "validate_v38_terminal_review" for trace in traces.values()) == 74
    assert receipt["expanded_failure_histogram"] == {"CANONICAL_SCHEMA": 683, "CROSS_EQUALITY_RUN_ID": 38, "LINEAGE_MISMATCH": 456}
    assert set(receipt["temporary_os_family_receipts"]) == {"V16_22", "V16_23", "V16_37"}
    assert receipt["pytest_command"] == "services/api/.venv/bin/python -m pytest -q services/api/tests/test_run_pmo1_phase_b_stdlib_manifest_acquisition_v1.py services/api/tests/test_supervise_pmo1_phase_b_stdlib_manifest_acquisition_v1.py"
    exact_names = sorted(name for name, value in globals().items() if name.startswith("test_v38_") and callable(value))
    assert exact_names == sorted(request["v38_delta_coverage"]["test_ids"])


@pytest.mark.parametrize(("pointer", "value", "code", "order"), [("/authority/runtime_execution", True, "CANONICAL_SCHEMA", 8), ("/verdict", "FAIL_REVIEW", "CANONICAL_SCHEMA", 8), ("/findings", [{"id": "P0", "severity": "P0"}], "CANONICAL_SCHEMA", 8), ("/severity_counts/P0", 1, "CANONICAL_SCHEMA", 8), ("/design_request/sha256", "1" * 64, "LINEAGE_MISMATCH", 9), ("/inherited_v16_execution_receipt/pytest_exit_code", 99, "CANONICAL_SCHEMA", 8)])
def test_terminal_v38_validator_rejects_review_examples(pointer, value, code, order):
    request, authenticated, receipt, implementation_hashes = _v38_context()
    prospective = supervisor.construct_v38_prospective_fd53(request, authenticated_refs=authenticated, session_receipt=receipt, implementation_hashes=implementation_hashes)["fd53"]
    mutated = supervisor.apply_v34_mutation({"fd53": prospective}, "/fd53" + pointer, {"operation": "REPLACE", "value": value})["fd53"]
    mutated["self_sha256"] = supervisor._v34_normalized_self(mutated)
    with pytest.raises(supervisor.V38ValidationFailure) as captured:
        supervisor.validate_v38_terminal_review(mutated, request, authenticated_refs=authenticated, implementation_hashes=implementation_hashes, expected_candidate=prospective)
    assert (captured.value.code, captured.value.order) == (code, order)
