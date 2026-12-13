"""Retain native measurements across a display-only label correction."""

import ast
import hashlib
import json
import zipfile

from experiments.advance_matrix import ROOT
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES


def prove_display_only(old):
    assert old != IMPLEMENTATION_HASH
    current = {n.replace("\\", "/"): h for n, h in SOURCE_HASHES.items()}
    changed = []
    with zipfile.ZipFile(ROOT / "results/source" / (old + ".zip")) as saved:
        manifest = {
            n.replace("\\", "/"): h
            for n, h in json.loads(saved.read("source-manifest.json")).items()
        }
        assert set(manifest) == set(current)
        for name, digest in current.items():
            original = saved.read(name)
            assert hashlib.sha256(original).hexdigest() == manifest[name]
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
            if digest != manifest[name]:
                assert name == "web/map.js", ("Unexpected change in measured implementation", name)
                changed.append(name)
    assert changed == ["web/map.js"]
    return {
        "recorded_source": old,
        "current_source": IMPLEMENTATION_HASH,
        "changed_files": changed,
        "native_files_byte_identical": True,
        "reason": "Map label reads the recorded adaptive strategy; native simulation and services unchanged.",
    }


def prove_unchanged_signal_path(old, mode):
    """Only bodies of unused signal-free classes may differ; common code is exact."""
    assert mode in ("local", "fixed"), "Never reuse a changed reservation algorithm"
    current = {n.replace("\\", "/"): h for n, h in SOURCE_HASHES.items()}
    allowed = {
        "services/edge/reservation_hybrid.py": "HybridController",
        "simulation/reservation_adapter.py": "ReservationAdapter",
    }
    changed = []
    with zipfile.ZipFile(ROOT / "results/source" / (old + ".zip")) as saved:
        manifest = {
            n.replace("\\", "/"): h
            for n, h in json.loads(saved.read("source-manifest.json")).items()
        }
        assert set(manifest) == set(current)
        for name, digest in current.items():
            original, content = saved.read(name), (ROOT / name).read_bytes()
            assert hashlib.sha256(original).hexdigest() == manifest[name]
            assert hashlib.sha256(content).hexdigest() == digest
            if digest == manifest[name]:
                continue
            assert name in allowed, ("Changed active signal implementation", name)
            trees = [ast.parse(s.decode("utf-8-sig")) for s in (original, content)]
            for tree in trees:
                classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
                assert len(classes) == 1 and classes[0].name == allowed[name]
                cls = classes[0]
                assert not cls.decorator_list
                for method in cls.body:
                    assert isinstance(method, ast.FunctionDef), (
                        "No changed class-level side effects"
                    )
                    assert not method.decorator_list
                    assert all(isinstance(d, ast.Constant) for d in method.args.defaults)
                    assert all(
                        d is None or isinstance(d, ast.Constant) for d in method.args.kw_defaults
                    )
                # These classes are not instantiated by the signal runner.
                cls.body = []
            assert ast.dump(trees[0]) == ast.dump(trees[1]), "Changed import or class construction"
            changed.append(name)
    assert changed and set(changed) <= set(allowed)
    runner = (ROOT / "simulation/autonomous_runner.py").read_text(encoding="utf-8")
    assert 'signal_control = bool(city and config["mode"] != "reservation")' in runner
    assert 'NativeSignalAdapter(c, j, meta, t, obs, emit, config["mode"])' in runner
    return {
        "recorded_source": old,
        "current_source": IMPLEMENTATION_HASH,
        "mode": mode,
        "changed_files": changed,
        "all_common_and_signal_files_byte_identical": True,
        "unused_class_import_ast_identical": True,
        "reason": "Only method bodies of the unused signal-free classes differ. The unchanged signal runner selects NativeSignalAdapter and the recorded baseline has 24 native signals.",
    }
