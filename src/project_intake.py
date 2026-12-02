"""Safe, temporary project intake for ChangeEcho's local dashboard."""

from __future__ import annotations

import base64
import binascii
import difflib
import io
import re
import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen


MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_EXPANDED_BYTES = 120 * 1024 * 1024
MAX_ARCHIVE_FILES = 10000
MAX_SOURCE_FILE_BYTES = 2 * 1024 * 1024
MAX_GITHUB_DOWNLOAD_BYTES = 40 * 1024 * 1024
IGNORED_PARTS = {".git", ".venv", "venv", "__pycache__", "node_modules"}


class IntakeError(ValueError):
    """An uploaded or remote project could not be accepted safely."""


@dataclass
class ProjectContext:
    session_id: str
    project_name: str
    project_root: Path
    diff_text: str
    source: str
    temp_dir: tempfile.TemporaryDirectory
    owner_user_id: Optional[str] = None
    baseline_root: Optional[Path] = None
    baseline_name: str = ""
    warnings: List[str] = field(default_factory=list)
    test_locations: Dict[str, str] = field(default_factory=dict)
    traces: Dict[str, List[str]] = field(default_factory=dict)
    # nodeid -> {relative source file -> [[first, last], ...]} executed lines, recorded on the modified tree
    lines: Dict[str, Dict[str, List[List[int]]]] = field(default_factory=dict)
    latest_report: Optional[Dict] = None
    github_repository_url: Optional[str] = None
    github_base_ref: Optional[str] = None
    github_head_ref: Optional[str] = None


class ProjectIntake:
    """Owns short-lived analysis workspaces created from user input."""

    def __init__(self, max_sessions: int = 8):
        self.max_sessions = max_sessions
        self.contexts: Dict[str, ProjectContext] = {}

    def from_zips(
        self,
        project_zip_base64: str,
        baseline_zip_base64: Optional[str] = None,
        diff_text: Optional[str] = None,
    ) -> ProjectContext:
        if not project_zip_base64:
            raise IntakeError("Choose a ZIP file containing the changed project.")
        if not (diff_text or "").strip() and not baseline_zip_base64:
            raise IntakeError("Add a Git diff or a baseline ZIP so ChangeEcho can identify what changed.")
        if diff_text:
            if not self._looks_like_git_diff(diff_text):
                raise IntakeError("The patch must be a unified Git diff containing `diff --git` file sections.")
            self._validate_diff_paths(diff_text)

        temp_dir = tempfile.TemporaryDirectory(prefix="changeecho-")
        workspace = Path(temp_dir.name)
        baseline_root: Optional[Path] = None
        try:
            project_root = self._extract_zip(project_zip_base64, workspace / "changed")
            warnings: List[str] = []
            if baseline_zip_base64:
                baseline_root = self._extract_zip(baseline_zip_base64, workspace / "baseline")
                generated_diff, diff_warnings = self._build_diff(baseline_root, project_root)
                warnings.extend(diff_warnings)
                if diff_text and diff_text.strip():
                    generated_diff = diff_text
                elif not generated_diff.strip():
                    raise IntakeError("The baseline and changed ZIP files contain no detectable source differences.")
            else:
                generated_diff = diff_text or ""

            return self._save_context(
                temp_dir,
                project_root,
                generated_diff,
                "ZIP upload",
                warnings,
                project_root.name or "Uploaded project",
                baseline_root=baseline_root,
                baseline_name=baseline_root.name if baseline_root else "Baseline project",
            )
        except Exception:
            temp_dir.cleanup()
            raise

    def from_github(self, repository_url: str, base_ref: str, head_ref: str) -> ProjectContext:
        owner, repository = self._parse_github_url(repository_url)
        base_ref = self._validate_ref(base_ref, "base")
        head_ref = self._validate_ref(head_ref, "changed")
        temp_dir = tempfile.TemporaryDirectory(prefix="changeecho-github-")
        workspace = Path(temp_dir.name)
        try:
            base_bytes = self._download_github_archive(owner, repository, base_ref)
            head_bytes = self._download_github_archive(owner, repository, head_ref)
            baseline_root = self._extract_archive_bytes(base_bytes, workspace / "baseline")
            project_root = self._extract_archive_bytes(head_bytes, workspace / "changed")
            diff_text, warnings = self._build_diff(baseline_root, project_root)
            if not diff_text.strip():
                raise IntakeError("The selected GitHub refs contain no detectable source differences.")
            context = self._save_context(
                temp_dir,
                project_root,
                diff_text,
                "Public GitHub repository",
                warnings,
                f"{owner}/{repository}: {base_ref} -> {head_ref}",
                baseline_root=baseline_root,
                baseline_name=f"Baseline: {base_ref}",
            )
            context.github_repository_url = f"https://github.com/{owner}/{repository}"
            context.github_base_ref = base_ref
            context.github_head_ref = head_ref
            return context
        except Exception:
            temp_dir.cleanup()
            raise

    def get(self, session_id: str) -> ProjectContext:
        context = self.contexts.get(session_id)
        if context is None:
            raise IntakeError("This analysis session expired. Submit the project again to start a new analysis.")
        return context

    def _save_context(
        self,
        temp_dir: tempfile.TemporaryDirectory,
        project_root: Path,
        diff_text: str,
        source: str,
        warnings: List[str],
        project_name: str,
        baseline_root: Optional[Path] = None,
        baseline_name: str = "",
    ) -> ProjectContext:
        if len(self.contexts) >= self.max_sessions:
            oldest_id = next(iter(self.contexts))
            self.contexts.pop(oldest_id).temp_dir.cleanup()
        context = ProjectContext(
            session_id=uuid.uuid4().hex,
            project_name=project_name,
            project_root=project_root,
            diff_text=diff_text,
            source=source,
            temp_dir=temp_dir,
            baseline_root=baseline_root,
            baseline_name=baseline_name,
            warnings=warnings,
        )
        self.contexts[context.session_id] = context
        return context

    def _extract_zip(self, encoded_zip: str, destination: Path) -> Path:
        if len(encoded_zip) > ((MAX_ARCHIVE_BYTES + 2) // 3) * 4 + 8:
            raise IntakeError("ZIP files must be 40 MB or smaller.")
        try:
            archive_bytes = base64.b64decode(encoded_zip, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise IntakeError("The uploaded ZIP could not be decoded.") from exc
        return self._extract_archive_bytes(archive_bytes, destination)

    def _extract_archive_bytes(self, archive_bytes: bytes, destination: Path) -> Path:
        if len(archive_bytes) > MAX_ARCHIVE_BYTES:
            raise IntakeError("ZIP files must be 40 MB or smaller.")
        destination.mkdir(parents=True, exist_ok=True)
        expanded = 0
        entries = 0
        root = destination.resolve()
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                for info in archive.infolist():
                    entries += 1
                    if entries > MAX_ARCHIVE_FILES:
                        raise IntakeError("The ZIP contains too many files (maximum 10,000).")
                    normalized = info.filename.replace("\\", "/")
                    relative = PurePosixPath(normalized)
                    if relative.is_absolute() or ".." in relative.parts or (relative.parts and ":" in relative.parts[0]):
                        raise IntakeError("The ZIP contains an unsafe file path.")
                    if not relative.parts or any(part in IGNORED_PARTS for part in relative.parts):
                        continue
                    mode = (info.external_attr >> 16) & 0xFFFF
                    if (mode & 0o170000) == 0o120000:
                        raise IntakeError("The ZIP contains a symbolic link, which is not accepted.")
                    expanded += info.file_size
                    if expanded > MAX_EXPANDED_BYTES:
                        raise IntakeError("The uncompressed project exceeds the 120 MB limit.")
                    output = destination.joinpath(*relative.parts).resolve()
                    try:
                        output.relative_to(root)
                    except ValueError as exc:
                        raise IntakeError("The ZIP contains an unsafe file path.") from exc
                    if info.is_dir():
                        output.mkdir(parents=True, exist_ok=True)
                        continue
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, output.open("wb") as target:
                        shutil.copyfileobj(source, target)
        except zipfile.BadZipFile as exc:
            raise IntakeError("The uploaded file is not a valid ZIP archive.") from exc

        children = [child for child in destination.iterdir() if child.name not in {"__MACOSX", ".DS_Store"}]
        if len(children) == 1 and children[0].is_dir():
            return children[0]
        return destination

    def _build_diff(self, baseline: Path, changed: Path) -> tuple[str, List[str]]:
        old_files = self._source_files(baseline)
        new_files = self._source_files(changed)
        chunks: List[str] = []
        warnings: List[str] = []
        for relative in sorted(set(old_files) | set(new_files)):
            old_path = old_files.get(relative)
            new_path = new_files.get(relative)
            try:
                old_content = old_path.read_text(encoding="utf-8") if old_path else ""
                new_content = new_path.read_text(encoding="utf-8") if new_path else ""
            except (UnicodeDecodeError, OSError):
                warnings.append(f"Skipped binary or unreadable file in diff: {relative}")
                continue
            lines = list(difflib.unified_diff(
                old_content.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
            ))
            if lines:
                chunks.append(f"diff --git a/{relative} b/{relative}\n" + "".join(lines))
        return "".join(chunks), warnings

    def _source_files(self, root: Path) -> Dict[str, Path]:
        files: Dict[str, Path] = {}
        for path in root.rglob("*"):
            if not path.is_file() or any(part in IGNORED_PARTS for part in path.relative_to(root).parts):
                continue
            if path.stat().st_size > MAX_SOURCE_FILE_BYTES:
                continue
            relative = path.relative_to(root).as_posix()
            files[relative] = path
        return files

    @staticmethod
    def _looks_like_git_diff(diff_text: str) -> bool:
        return any(line.startswith("diff --git ") for line in diff_text.splitlines())

    @staticmethod
    def _validate_diff_paths(diff_text: str) -> None:
        for line in diff_text.splitlines():
            if line.startswith("diff --git "):
                parts = line.split()
                if len(parts) != 4:
                    raise IntakeError("Diff paths with ambiguous quoting or spacing are not supported.")
                paths = ((parts[2], "a/"), (parts[3], "b/"))
            elif line.startswith("--- "):
                paths = ((line[4:].split("\t", 1)[0], "a/"),)
            elif line.startswith("+++ "):
                paths = ((line[4:].split("\t", 1)[0], "b/"),)
            else:
                continue

            for value, prefix in paths:
                if value == "/dev/null":
                    continue
                if not value.startswith(prefix):
                    raise IntakeError("Diff paths must use relative `a/` and `b/` project paths.")
                relative = PurePosixPath(value[len(prefix):].replace("\\", "/"))
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or not relative.parts
                    or ":" in relative.parts[0]
                ):
                    raise IntakeError("The diff contains a path outside the supplied project.")

    @staticmethod
    def _parse_github_url(repository_url: str) -> tuple[str, str]:
        parsed = urlsplit(repository_url.strip())
        if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.username or parsed.password:
            raise IntakeError("Use a public GitHub URL such as https://github.com/owner/repository.")
        if parsed.query or parsed.fragment or parsed.port:
            raise IntakeError("The GitHub URL must point directly to a public repository.")
        parts = [unquote(part) for part in parsed.path.strip("/").split("/") if part]
        if len(parts) == 2 and parts[1].endswith(".git"):
            parts[1] = parts[1][:-4]
        if len(parts) != 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part) for part in parts):
            raise IntakeError("Use a repository URL in the form https://github.com/owner/repository.")
        return parts[0], parts[1]

    @staticmethod
    def _validate_ref(ref: str, label: str) -> str:
        value = ref.strip()
        if (
            not value
            or len(value) > 128
            or value.startswith("-")
            or value.startswith("/")
            or value.endswith("/")
            or ".." in value
            or "//" in value
            or "@{" in value
            or not re.fullmatch(r"[A-Za-z0-9._/-]+", value)
        ):
            raise IntakeError(f"Enter a valid {label} branch, tag, or commit reference.")
        return value

    @staticmethod
    def _download_github_archive(owner: str, repository: str, ref: str) -> bytes:
        encoded_ref = quote(ref, safe="/")
        url = f"https://codeload.github.com/{owner}/{repository}/zip/{encoded_ref}"
        request = Request(url, headers={"User-Agent": "ChangeEcho/1.0"})
        try:
            with urlopen(request, timeout=25) as response:
                if urlsplit(response.geturl()).hostname != "codeload.github.com":
                    raise IntakeError("GitHub redirected to an unexpected download host.")
                data = response.read(MAX_GITHUB_DOWNLOAD_BYTES + 1)
        except HTTPError as exc:
            if exc.code == 404:
                raise IntakeError(f"GitHub could not find the repository or ref `{ref}`.") from exc
            raise IntakeError(f"GitHub download failed with HTTP {exc.code}.") from exc
        except (URLError, TimeoutError) as exc:
            raise IntakeError("Could not reach GitHub. Check the repository URL and connection.") from exc
        if len(data) > MAX_GITHUB_DOWNLOAD_BYTES:
            raise IntakeError("GitHub source archives must be 40 MB or smaller.")
        return data