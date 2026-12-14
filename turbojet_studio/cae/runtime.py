"""Invoke only an explicitly configured local worker, never a command from the ZIP."""
import subprocess
from pathlib import Path
from .job import encode, local


def run_worker(job_root: Path, name, spec, worker, timeout):
    exe = Path(worker)
    if not exe.is_absolute() or not exe.is_file():
        raise ValueError("Worker must be an absolute executable path")
    folder = local(job_root, "work/" + name)
    folder.mkdir(exist_ok=True, parents=True)
    request = local(job_root, folder / "request.json")
    request.write_bytes(encode(spec))
    try:
        p = subprocess.run([str(exe), str(request)], cwd=Path(job_root).resolve(),
                           capture_output=True, timeout=timeout, check=False)
        code, out, err = p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        code, out, err = None, getattr(exc, "stdout", None), getattr(exc, "stderr", None)
        err = (err or b"") + str(exc).encode()
    summary = dict(returncode=code, solver_completed=code == 0,
                   verification_passed=False, identity=spec["identity"])
    for filename, data in (("stdout.log", out), ("stderr.log", err), ("summary.json", encode(summary))):
        local(job_root, folder / filename).write_bytes(data or b"")
    return dict(summary=summary, stdout=out or b"", stderr=err or b"")
