"""Shared ONNX Runtime session settings."""

import os

import onnxruntime as ort


def threads() -> int:
    configured = int(os.environ.get("CPU_THREADS", "0") or 0)
    if configured > 0:
        return configured
    try:
        available = len(os.sched_getaffinity(0))
    except AttributeError:  # Windows and macOS
        available = os.cpu_count() or 2
    return max(1, min(8, available))


def session(path) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads()
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
