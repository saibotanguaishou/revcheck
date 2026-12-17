"""Read-only Git helpers: extract a project at a revision with `git archive`."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


class GitError(RuntimeError):
    pass


def find_git() -> str:
    found = shutil.which("git")
    if found:
        return found
    candidates: list[Path] = []
    if os.environ.get("REVCHECK_GIT_EXE"):
        candidates.append(Path(os.environ["REVCHECK_GIT_EXE"]))
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Git" / "cmd" / "git.exe")
    candidates += [Path(r"C:\Program Files\Git\cmd\git.exe"), Path(r"C:\Program Files\Git\bin\git.exe")]
    for c in candidates:
        if c.is_file():
            return str(c)
    raise GitError("未找到 git 可执行文件。请安装 Git，或设置 REVCHECK_GIT_EXE。")


def _git(repo: str, *args: str, binary: bool = False, timeout: float = 60):
    cmd = [find_git(), "-C", str(repo), *args]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise GitError(f"git 命令超时：{' '.join(args[:3])}") from e
    except OSError as e:
        raise GitError(f"无法执行 git：{e}") from e
    if p.returncode != 0:
        err = (p.stderr or b"").decode("utf-8", errors="replace").strip()
        raise GitError(f"git {' '.join(args[:3])} 失败：{err[:500]}")
    return p.stdout if binary else p.stdout.decode("utf-8", errors="replace")


def verify_rev(repo: str, rev: str) -> str:
    out = _git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()
    if not out:
        raise GitError(f"无法解析版本 {rev}")
    return out


def list_manifests(repo: str, rev: str) -> list[str]:
    out = _git(repo, "ls-tree", "-r", "--name-only", rev)
    manifests = []
    for line in out.splitlines():
        line = line.strip()
        if line.lower().endswith(".eprj3"):
            manifests.append(line)
    return manifests


def detect_project_dir(repo: str, rev: str) -> str:
    manifests = list_manifests(repo, rev)
    if not manifests:
        raise GitError(f"版本 {rev} 中没有 .eprj3 工程清单")
    if len(manifests) > 1:
        raise GitError(f"版本 {rev} 中有 {len(manifests)} 个 .eprj3 工程清单，请用 --project 指定工程文件夹：{manifests[:6]}")
    return str(PurePosixPath(manifests[0]).parent)


def normalize_project_path(project: str) -> str:
    p = project.replace("\\", "/").strip().strip("/")
    if p.endswith(".eprj3"):
        p = str(PurePosixPath(p).parent)
    pp = PurePosixPath(p)
    if pp.is_absolute() or ".." in pp.parts:
        raise GitError("--project 必须是仓库根目录下的相对路径，不能是绝对路径或包含 ..")
    if p in ("", "."):
        return "."
    return str(pp)


def archive_project(repo: str, rev: str, project_dir: str, dest_root: str | None = None) -> tuple[Path, Path]:
    """Extract only `project_dir` at `rev` into a temp directory.

    Returns (temp_root, extracted_project_dir). Caller owns temp_root cleanup.
    """
    verify_rev(repo, rev)
    proj = normalize_project_path(project_dir)
    spec = "." if proj == "." else proj
    data = _git(repo, "archive", "--format=tar", rev, "--", spec, binary=True, timeout=120)
    root = Path(dest_root or tempfile.mkdtemp(prefix="revcheck_git_"))
    root.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tf:
            members = tf.getmembers()
            for m in members:
                name = m.name.replace("\\", "/")
                parts = [part for part in name.split("/") if part not in ("", ".")]
                if name.startswith("/") or any(part == ".." for part in parts):
                    raise GitError(f"git archive 返回了不安全的路径：{m.name}")
            # Python 3.12+ supports filter='data'; older versions extract after manual checks.
            try:
                tf.extractall(root, filter="data")
            except TypeError:
                tf.extractall(root)
    except tarfile.TarError as e:
        raise GitError(f"无法解包 git archive：{e}") from e
    project_path = root if proj == "." else root / proj
    if not project_path.is_dir():
        raise GitError(f"仓库版本 {rev} 中不存在工程文件夹：{proj}")
    return root, project_path
