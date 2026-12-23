"""Run DuckDB SQL inside an Agent Sandbox pod on the local kind cluster, driven through kubectl."""
from __future__ import annotations

import json
import re
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

DEFAULT_CONTEXT = "kind-gkeagents"
MANIFEST = Path(__file__).resolve().parents[3] / "local" / "manifests" / "sandbox.yaml"

# Runs inside the sandbox. Loads each /work/data/*.json into a table, then locks DuckDB down
# (no file or network access, config frozen) before running the model-written SQL.
RUNNER = r'''
import duckdb, glob, json, os, sys
con = duckdb.connect()
for path in sorted(glob.glob("/work/data/*.json")):
    name = os.path.splitext(os.path.basename(path))[0]
    con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM read_json_auto(?)', [path])
con.execute("SET enable_external_access=false")
con.execute("SET lock_configuration=true")
sql = open("/work/query.sql").read()
cur = con.execute(sql)
cols = [d[0] for d in cur.description] if cur.description else []
rows = cur.fetchmany(201) if cols else []
print(json.dumps({"columns": cols, "rows": rows[:200], "truncated": len(rows) > 200}, default=str))
'''


@dataclass
class ExecResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], str | None, float], ExecResult]


def subprocess_runner(argv: Sequence[str], stdin: str | None, timeout: float) -> ExecResult:
    p = subprocess.run(list(argv), input=stdin, capture_output=True, text=True, timeout=timeout)
    return ExecResult(p.returncode, p.stdout, p.stderr)


class SandboxError(Exception):
    pass


class Sandbox:
    """One short-lived Sandbox per run. Use as a context manager so it is always deleted."""

    def __init__(self, context: str = DEFAULT_CONTEXT, runner: Runner = subprocess_runner,
                 manifest: Path = MANIFEST):
        self.context = context
        self._run = runner
        self._manifest = manifest
        self.name = f"sb-{uuid.uuid4().hex[:8]}"
        self._created = False

    def _kubectl(self, *args: str, stdin: str | None = None, timeout: float = 60) -> ExecResult:
        return self._run(["kubectl", "--context", self.context, *args], stdin, timeout)

    def __enter__(self) -> "Sandbox":
        text = re.sub(r"(?m)^(  name: )duckdb-demo$", rf"\g<1>{self.name}", self._manifest.read_text())
        if self.name not in text:
            raise SandboxError("could not set sandbox name in manifest")
        r = self._kubectl("apply", "-f", "-", stdin=text)
        if r.returncode:
            raise SandboxError(f"apply failed: {r.stderr.strip()}")
        self._created = True
        r = self._kubectl("wait", "--for=condition=Ready", f"pod/{self.name}", "--timeout=120s", timeout=150)
        if r.returncode:
            raise SandboxError(f"sandbox not ready: {r.stderr.strip()}")
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self._created:
            self._kubectl("delete", "sandbox", self.name, "--ignore-not-found", "--wait=false")
            self._created = False

    def put_text(self, remote_path: str, text: str, tmpdir: Path) -> None:
        local = tmpdir / f"upload-{uuid.uuid4().hex[:6]}"
        local.write_text(text)
        r = self._kubectl("cp", str(local), f"{self.name}:{remote_path}")
        local.unlink(missing_ok=True)
        if r.returncode:
            raise SandboxError(f"copy failed: {r.stderr.strip()}")

    def run_sql(self, sql: str, datasets: dict[str, list[dict]], tmpdir: Path, timeout: float = 60) -> dict:
        """Copy datasets in as JSON, run the SQL, return {columns, rows, truncated}."""
        self._kubectl("exec", self.name, "--", "mkdir", "-p", "/work/data")
        for name, rows in datasets.items():
            self.put_text(f"/work/data/{name}.json", json.dumps(rows), tmpdir)
        self.put_text("/work/query.sql", sql, tmpdir)
        self.put_text("/work/runner.py", RUNNER, tmpdir)
        r = self._kubectl("exec", self.name, "--", "python", "/work/runner.py", timeout=timeout)
        if r.returncode:
            # DuckDB errors are useful to the model: surface the last line, not a full traceback.
            err = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
            raise SandboxError(err)
        return json.loads(r.stdout)
