#!/usr/bin/env python3
"""
Single-file cross-platform runner for the RWA Real Estate Tokenization lab.
Works on Windows, Linux, macOS, and WSL using only the Python standard library.

Examples:
  python run.py                   # Setup (if needed) + start Anvil, IPFS, API, Web (Ctrl+C to stop)
  python run.py gui               # Open easy-to-use desktop GUI
  python run.py --chain besu      # Same stack on Hyperledger Besu QBFT (requires Docker)
  python run.py --bg              # Start in background and return to shell
  python run.py status            # Check health of Chain, IPFS, API, and Web
  python run.py seed-demo         # Populate 3 showcase properties + sales + dividend + AML alert
  python run.py down              # Stop background services cleanly
  python run.py reset             # Stop and wipe local chain state, DB, IPFS repo, deployments
"""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import queue
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN_DIR = ROOT / "scripts" / ".run"
BIN_DIR = RUN_DIR / "bin"
ANVIL_STATE = RUN_DIR / "anvil-state.json"
KUBO_VERSION = os.environ.get("KUBO_VERSION", "v0.32.1")
FOUNDRY_FALLBACK_TAG = "v1.10.1"
IS_WIN = sys.platform.startswith("win")
_LOG_SINK = None


class RunnerError(RuntimeError):
    pass


def rmtree_force(path: Path) -> None:
    if not path.exists():
        return

    def _on_err(func, p, _exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    shutil.rmtree(path, onerror=_on_err)


def log(msg: str) -> None:
    line = f"==> {msg}"
    if _LOG_SINK is not None:
        _LOG_SINK(line)
    else:
        print(line, flush=True)


def warn(msg: str) -> None:
    line = f"[warn] {msg}"
    if _LOG_SINK is not None:
        _LOG_SINK(line)
    else:
        print(line, file=sys.stderr, flush=True)


def run_logged(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
    if _LOG_SINK is None:
        return subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, check=check)
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        _LOG_SINK(line.rstrip("\r\n"))
    rc = proc.wait()
    if check and rc != 0:
        raise subprocess.CalledProcessError(rc, cmd)
    return subprocess.CompletedProcess(cmd, rc)


def find_exe(name: str, extra_dirs: list[Path] | None = None) -> str | None:
    candidates = [name]
    if IS_WIN and not name.endswith(".exe"):
        candidates = [f"{name}.exe", f"{name}.cmd", name]
    for d in extra_dirs or []:
        for c in candidates:
            p = d / c
            if p.is_file():
                return str(p)
    for c in candidates:
        found = shutil.which(c)
        if found:
            return found
    return None


def foundry_dirs() -> list[Path]:
    home = Path.home()
    return [home / ".foundry" / "bin", home / ".local" / "bin"]


def load_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        env[key] = val
    return env


def ensure_env_file() -> dict[str, str]:
    env_path = ROOT / ".env"
    example_path = ROOT / ".env.example"
    if not env_path.is_file() and example_path.is_file():
        shutil.copyfile(example_path, env_path)
        log("Created .env from .env.example")
    merged = load_env_file(env_path)
    for k, v in os.environ.items():
        merged[k] = v
    return merged


def venv_paths() -> tuple[Path, Path, Path]:
    venv_dir = ROOT / ".venv"
    if IS_WIN:
        scripts = venv_dir / "Scripts"
        return scripts / "python.exe", scripts / "alembic.exe", scripts / "uvicorn.exe"
    bin_dir = venv_dir / "bin"
    return bin_dir / "python", bin_dir / "alembic", bin_dir / "uvicorn"


def find_venv_base_python() -> str:
    if sys.version_info < (3, 14):
        return sys.executable
    candidates: list[Path] = []
    if IS_WIN:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        for ver in ("Python312", "Python313", "Python311"):
            candidates.append(local / "Programs" / "Python" / ver / "python.exe")
        for ver in ("-3.12", "-3.13", "-3.11"):
            res = subprocess.run(["py", ver, "-c", "import sys; print(sys.executable)"], capture_output=True, text=True)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
    else:
        for name in ("python3.12", "python3.13", "python3.11"):
            found = shutil.which(name)
            if found:
                return found
    for c in candidates:
        if c.is_file():
            return str(c)
    return sys.executable


def ensure_python_venv(force_install: bool = False) -> tuple[str, str, str]:
    py, alembic, uvicorn = venv_paths()
    if py.is_file() and (not alembic.is_file() or not uvicorn.is_file()):
        res = subprocess.run([str(py), "-c", "import sys; print(sys.version_info[:2] >= (3, 14))"], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip() == "True":
            base = find_venv_base_python()
            if base != sys.executable:
                log("Recreating .venv with compatible Python (<3.14)")
                shutil.rmtree(ROOT / ".venv", ignore_errors=True)
    if not py.is_file():
        base_py = find_venv_base_python()
        log(f"Creating Python virtualenv in .venv ({base_py})")
        run_logged([base_py, "-m", "venv", str(ROOT / ".venv")])
    if force_install or not alembic.is_file() or not uvicorn.is_file():
        log("Installing backend Python dependencies (backend/requirements.txt)")
        run_logged([str(py), "-m", "pip", "install", "-r", str(ROOT / "backend" / "requirements.txt")])
    if not py.is_file() or not alembic.is_file() or not uvicorn.is_file():
        raise RunnerError(".venv is missing python, alembic, or uvicorn after installation.")
    return str(py), str(alembic), str(uvicorn)


def ensure_frontend_deps(force_install: bool = False) -> str:
    npm = find_exe("npm")
    if not npm:
        raise RunnerError("Node.js / npm not found. Install Node.js 20+ from https://nodejs.org/")
    node_modules = ROOT / "frontend" / "node_modules"
    if force_install or not node_modules.is_dir():
        log("Installing frontend dependencies (npm install)")
        run_logged([npm, "install"], cwd=ROOT / "frontend")
    return npm


def ensure_foundry() -> dict[str, str]:
    dirs = foundry_dirs()
    forge = find_exe("forge", dirs)
    cast = find_exe("cast", dirs)
    anvil = find_exe("anvil", dirs)
    if forge and cast and anvil:
        return {"forge": forge, "cast": cast, "anvil": anvil}

    dest = Path.home() / ".foundry" / "bin"
    dest.mkdir(parents=True, exist_ok=True)
    os_name = platform.system().lower()
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if not arch:
        raise RunnerError(f"Unsupported architecture for Foundry auto-install: {machine}")

    plat_map = {"windows": "win32", "linux": "linux", "darwin": "darwin"}
    plat = plat_map.get(os_name)
    if not plat:
        raise RunnerError(f"Unsupported OS for Foundry auto-install: {os_name}")
    ext = "zip" if os_name == "windows" else "tar.gz"

    tag = FOUNDRY_FALLBACK_TAG
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/foundry-rs/foundry/releases/latest",
            headers={"User-Agent": "rwa-lab-runner/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            tag = json.loads(resp.read().decode("utf-8")).get("tag_name") or tag
    except Exception:
        pass

    url = f"https://github.com/foundry-rs/foundry/releases/download/{tag}/foundry_{tag}_{plat}_{arch}.{ext}"
    log(f"Downloading Foundry {tag} from {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "rwa-lab-runner/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = resp.read()

    if ext == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            zf.extractall(dest)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            tf.extractall(dest)
        for p in dest.iterdir():
            if p.is_file():
                p.chmod(0o755)

    forge = find_exe("forge", dirs)
    cast = find_exe("cast", dirs)
    anvil = find_exe("anvil", dirs)
    if not (forge and cast and anvil):
        raise RunnerError(f"Foundry binaries missing in {dest} after download.")
    log(f"Installed Foundry {tag} to {dest}")
    return {"forge": forge, "cast": cast, "anvil": anvil}


def ensure_kubo() -> str:
    existing = find_exe("ipfs", [BIN_DIR])
    if existing:
        return existing

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    os_name = platform.system().lower()
    machine = platform.machine().lower()
    arch_map = {
        "x86_64": "amd64",
        "amd64": "amd64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }
    arch = arch_map.get(machine)
    if not arch:
        raise RunnerError(f"Unsupported CPU architecture for Kubo auto-download: {machine}")

    if os_name == "windows":
        ext = "zip"
        bin_name = "ipfs.exe"
    elif os_name in ("linux", "darwin"):
        ext = "tar.gz"
        bin_name = "ipfs"
    else:
        raise RunnerError(f"Unsupported OS for Kubo auto-download: {os_name}")

    archive = f"kubo_{KUBO_VERSION}_{os_name}-{arch}.{ext}"
    url = f"https://github.com/ipfs/kubo/releases/download/{KUBO_VERSION}/{archive}"
    dest = BIN_DIR / bin_name

    log(f"Downloading Kubo {KUBO_VERSION} from {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "rwa-lab-runner/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()

    if ext == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            target = next((n for n in zf.namelist() if n.endswith(f"/{bin_name}") or n == bin_name), None)
            if not target:
                raise RunnerError(f"Could not find {bin_name} inside {archive}")
            with zf.open(target) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            member = next((m for m in tf.getmembers() if m.name.endswith(f"/{bin_name}") or m.name == bin_name), None)
            if not member:
                raise RunnerError(f"Could not find {bin_name} inside {archive}")
            src = tf.extractfile(member)
            if src is None:
                raise RunnerError(f"Failed to extract {bin_name} from {archive}")
            with src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
        dest.chmod(0o755)

    log(f"Installed Kubo to {dest}")
    return str(dest)


def check_chain_tools(chain: str) -> dict[str, str]:
    tools: dict[str, str] = {}
    if chain == "anvil":
        foundry = ensure_foundry()
        tools.update(foundry)
    elif chain == "besu":
        dirs = foundry_dirs()
        forge = find_exe("forge", dirs)
        cast = find_exe("cast", dirs)
        if not forge or not cast:
            foundry = ensure_foundry()
            forge, cast = foundry["forge"], foundry["cast"]
        docker = find_exe("docker")
        if not docker:
            raise RunnerError("Docker not found. CHAIN=besu requires Docker Desktop / Docker Engine.")
        tools["forge"] = forge
        tools["cast"] = cast
        tools["docker"] = docker
    return tools


def http_ok(url: str, method: str = "GET", json_body: dict | None = None, timeout: float = 2.0) -> tuple[bool, bytes]:
    data = json.dumps(json_body).encode("utf-8") if json_body is not None else None
    headers = {"Content-Type": "application/json"} if json_body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400, resp.read()
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, b""


def rpc_call(rpc_url: str, method: str, params: list | None = None) -> dict | None:
    ok, raw = http_ok(
        rpc_url,
        method="POST",
        json_body={"jsonrpc": "2.0", "method": method, "params": params or [], "id": 1},
        timeout=2.5,
    )
    if not ok or not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return None


def wait_until(desc: str, check_fn, timeout_s: float = 30.0, interval_s: float = 0.5) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if check_fn():
            return
        time.sleep(interval_s)
    raise RunnerError(f"Timed out waiting for {desc}")


def spawn_process(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
    pid_path: Path,
) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {
        "cwd": str(cwd),
        "env": env,
        "stderr": subprocess.STDOUT,
    }
    if IS_WIN:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    with open(log_path, "wb") as log_file:
        kwargs["stdout"] = log_file
        proc = subprocess.Popen(cmd, **kwargs)
    pid_path.write_text(str(proc.pid), encoding="utf-8")
    return proc


def stop_pid(pid: int, label: str, graceful_sig: int | None = None, wait_s: float = 12.0) -> None:
    if pid <= 0:
        return
    if IS_WIN:
        if graceful_sig == getattr(signal, "CTRL_BREAK_EVENT", None):
            try:
                os.kill(pid, signal.CTRL_BREAK_EVENT)
            except OSError:
                pass
            deadline = time.time() + min(wait_s, 6.0)
            while time.time() < deadline:
                res = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                    capture_output=True,
                    text=True,
                )
                if str(pid) not in res.stdout:
                    log(f"Stopped {label} (PID {pid})")
                    return
                time.sleep(0.3)
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        log(f"Stopped {label} (PID {pid})")
        return

    try:
        os.kill(pid, 0)
    except OSError:
        return
    sig = graceful_sig or signal.SIGTERM
    try:
        os.killpg(pid, sig)
    except OSError:
        try:
            os.kill(pid, sig)
        except OSError:
            return
    deadline = time.time() + wait_s
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.2)
        except OSError:
            log(f"Stopped {label} (PID {pid})")
            return
    warn(f"{label} (PID {pid}) did not exit on {sig}; sending SIGINT")
    try:
        os.killpg(pid, signal.SIGINT)
    except OSError:
        pass


def read_pid(pid_path: Path) -> int | None:
    if not pid_path.is_file():
        return None
    try:
        return int(pid_path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def is_pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if IS_WIN:
        res = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in res.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def compose_cmd(docker_exe: str, *args: str) -> list[str]:
    res = subprocess.run([docker_exe, "compose", "version"], capture_output=True)
    if res.returncode == 0:
        return [docker_exe, "compose", "-f", str(ROOT / "besu" / "docker-compose.yml"), *args]
    return ["docker-compose", "-f", str(ROOT / "besu" / "docker-compose.yml"), *args]


def contract_has_code(cast_exe: str, rpc_url: str, addr: str) -> bool:
    if not addr:
        return False
    res = subprocess.run([cast_exe, "code", addr, "--rpc-url", rpc_url], capture_output=True, text=True)
    if res.returncode != 0:
        return False
    code = res.stdout.strip()
    return bool(code and code not in ("0x", "0x0"))


def cast_call_ok(cast_exe: str, rpc_url: str, addr: str, sig: str, *args: str, retries: int = 1) -> bool:
    if not addr:
        return False
    for _ in range(retries):
        res = subprocess.run([cast_exe, "call", addr, sig, *args, "--rpc-url", rpc_url], capture_output=True)
        if res.returncode == 0:
            return True
        if retries > 1:
            time.sleep(2)
    return False


def deploy_contracts_if_needed(
    chain: str,
    rpc_url: str,
    deploy_json: Path,
    forge_exe: str,
    cast_exe: str,
    env: dict[str, str],
) -> None:
    deployments_rel = f"../deployments/{deploy_json.name}"
    need_deploy = True
    data: dict = {}

    if deploy_json.is_file():
        try:
            data = json.loads(deploy_json.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        reg = str(data.get("IdentityRegistry") or "")
        fac = str(data.get("AssetFactory") or "")
        if contract_has_code(cast_exe, rpc_url, reg) and contract_has_code(cast_exe, rpc_url, fac):
            need_deploy = False
            log(f"SKIP deploy: IdentityRegistry ({reg}) and AssetFactory ({fac}) already have code")
            retries = 8 if chain == "besu" else 1
            market = str(data.get("Marketplace") or "")
            sale = str(data.get("PrimarySale") or "")
            ok_market = cast_call_ok(cast_exe, rpc_url, market, "nextListingId()(uint256)", retries=retries)
            ok_sale = cast_call_ok(
                cast_exe,
                rpc_url,
                sale,
                "sales(address)(address,uint256,address,uint256,bool)",
                "0x0000000000000000000000000000000000000000",
                retries=retries,
            )
            if not (ok_market and ok_sale):
                raise RunnerError("Deployed contracts look outdated. Run 'python run.py reset' and retry.")

    forge_env = env.copy()
    forge_env.pop("CHAIN", None)
    slow_flag = ["--slow"] if chain == "besu" else []

    if need_deploy:
        log("Building & deploying smart contracts (forge build + Deploy.s.sol)")
        run_logged([forge_exe, "build"], cwd=ROOT / "contracts", env=forge_env)
        deploy_env = forge_env.copy()
        deploy_env["DEPLOY_OUT"] = deployments_rel
        deploy_env["DEPLOY_RPC_URL"] = rpc_url
        run_logged(
            [
                forge_exe,
                "script",
                "script/Deploy.s.sol:Deploy",
                "--rpc-url",
                rpc_url,
                "--broadcast",
                "--non-interactive",
                *slow_flag,
                "-vv",
            ],
            cwd=ROOT / "contracts",
            env=deploy_env,
        )
        data = json.loads(deploy_json.read_text(encoding="utf-8"))

    # Incremental deployments for DocumentRegistry & RiskAnchor if absent on chain
    for contract_key, script_target, out_env_var, tmp_name in [
        ("DocumentRegistry", "script/DeployDocumentRegistry.s.sol:DeployDocumentRegistry", "DOCREG_OUT", f".docreg-{chain}.txt"),
        ("RiskAnchor", "script/DeployRiskAnchor.s.sol:DeployRiskAnchor", "RISKANCHOR_OUT", f".riskanchor-{chain}.txt"),
    ]:
        addr = str(data.get(contract_key) or "")
        if contract_has_code(cast_exe, rpc_url, addr):
            log(f"SKIP {contract_key}: {addr} has code")
            continue
        log(f"Deploying {contract_key}")
        run_logged([forge_exe, "build"], cwd=ROOT / "contracts", env=forge_env)
        inc_env = forge_env.copy()
        inc_env["IDENTITY_REGISTRY"] = str(data["IdentityRegistry"])
        inc_env[out_env_var] = f"../deployments/{tmp_name}"
        run_logged(
            [
                forge_exe,
                "script",
                script_target,
                "--rpc-url",
                rpc_url,
                "--broadcast",
                "--non-interactive",
                *slow_flag,
                "-vv",
            ],
            cwd=ROOT / "contracts",
            env=inc_env,
        )
        tmp_file = ROOT / "deployments" / tmp_name
        data[contract_key] = tmp_file.read_text(encoding="utf-8").strip()
        tmp_file.unlink(missing_ok=True)
        deploy_json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def init_and_start_ipfs(ipfs_exe: str, ipfs_api: str, env: dict[str, str]) -> subprocess.Popen | None:
    ipfs_path = RUN_DIR / "ipfs"
    ipfs_env = env.copy()
    ipfs_env["IPFS_PATH"] = str(ipfs_path)

    if not ((ipfs_path / "config").is_file() and (ipfs_path / "blocks" / "SHARDING").is_file()):
        rmtree_force(ipfs_path)
        log(f"Initializing offline IPFS repo at {ipfs_path}")
        subprocess.run([ipfs_exe, "init", "--profile", "server"], env=ipfs_env, check=True)
        subprocess.run([ipfs_exe, "config", "Addresses.API", "/ip4/127.0.0.1/tcp/5001"], env=ipfs_env, check=True)
        subprocess.run([ipfs_exe, "config", "Addresses.Gateway", "/ip4/127.0.0.1/tcp/8080"], env=ipfs_env, check=True)
        subprocess.run([ipfs_exe, "config", "--json", "Addresses.Swarm", "[]"], env=ipfs_env, check=True)
        subprocess.run([ipfs_exe, "bootstrap", "rm", "--all"], env=ipfs_env, check=False)

    ok, _ = http_ok(f"{ipfs_api}/api/v0/id", method="POST")
    if ok:
        log(f"IPFS already running at {ipfs_api}")
        return None

    log(f"Starting local Kubo IPFS daemon (--offline, API {ipfs_api})")
    proc = spawn_process(
        [ipfs_exe, "daemon", "--offline"],
        cwd=ROOT,
        env=ipfs_env,
        log_path=RUN_DIR / "ipfs.log",
        pid_path=RUN_DIR / "ipfs.pid",
    )
    wait_until("IPFS daemon", lambda: http_ok(f"{ipfs_api}/api/v0/id", method="POST")[0], timeout_s=20.0)
    return proc


def chain_config(chain: str, env: dict[str, str]) -> tuple[str, int, Path, str]:
    if chain == "anvil":
        rpc_url = env.get("ANVIL_RPC_URL") or "http://127.0.0.1:8545"
        chain_id = 31337
        deploy_json = ROOT / "deployments" / "local.json"
        db_url = env.get("DATABASE_URL") or "sqlite:///backend/data/lab.db"
        return rpc_url, chain_id, deploy_json, db_url
    if chain == "besu":
        port = env.get("BESU_RPC_PORT") or "8546"
        rpc_url = env.get("BESU_RPC_URL") or f"http://127.0.0.1:{port}"
        chain_id = 2026
        deploy_json = ROOT / "deployments" / "besu.json"
        db_url = "sqlite:///backend/data/lab-besu.db"
        return rpc_url, chain_id, deploy_json, db_url
    raise RunnerError(f"Invalid chain '{chain}'. Must be 'anvil' or 'besu'.")


def cmd_setup(args: argparse.Namespace) -> None:
    ensure_env_file()
    ensure_python_venv(force_install=True)
    ensure_frontend_deps(force_install=True)
    ensure_kubo()
    ensure_foundry()
    log("Setup complete!")


def cmd_down(args: argparse.Namespace) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    for label, pid_file, sig in [
        ("frontend", RUN_DIR / "web.pid", None),
        ("ipfs", RUN_DIR / "ipfs.pid", None),
        ("api", RUN_DIR / "api.pid", None),
        ("anvil", RUN_DIR / "anvil.pid", signal.CTRL_BREAK_EVENT if IS_WIN else signal.SIGTERM),
    ]:
        pid = read_pid(pid_file)
        if pid and is_pid_alive(pid):
            stop_pid(pid, label, graceful_sig=sig)
        pid_file.unlink(missing_ok=True)

    chain_file = RUN_DIR / "chain"
    chain = args.chain or (chain_file.read_text(encoding="utf-8").strip() if chain_file.is_file() else "anvil")
    if chain == "besu":
        docker = find_exe("docker")
        if docker:
            log("Stopping Besu Docker containers (keeping volumes)")
            subprocess.run(compose_cmd(docker, "stop"), check=False)
    chain_file.unlink(missing_ok=True)
    log("All lab services stopped.")


def cmd_reset(args: argparse.Namespace) -> None:
    cmd_down(args)
    chain = args.chain or "anvil"
    if chain == "besu":
        docker = find_exe("docker")
        if docker:
            log("Removing Besu containers and volumes")
            subprocess.run(compose_cmd(docker, "down", "-v"), check=False)
        for p in [
            ROOT / "backend" / "data" / "lab-besu.db",
            ROOT / "backend" / "data" / "lab-besu.db-journal",
            ROOT / "backend" / "data" / "lab-besu.db-wal",
            ROOT / "backend" / "data" / "lab-besu.db-shm",
            ROOT / "deployments" / "besu.json",
        ]:
            p.unlink(missing_ok=True)
        rmtree_force(RUN_DIR / "ipfs")
        rmtree_force(ROOT / "contracts" / "broadcast")
        log("Besu lab reset complete.")
        return

    for p in [
        ANVIL_STATE,
        ROOT / "backend" / "data" / "lab.db",
        ROOT / "backend" / "data" / "lab.db-journal",
        ROOT / "backend" / "data" / "lab.db-wal",
        ROOT / "backend" / "data" / "lab.db-shm",
        ROOT / "deployments" / "local.json",
    ]:
        p.unlink(missing_ok=True)
    rmtree_force(RUN_DIR / "ipfs")
    rmtree_force(ROOT / "contracts" / "broadcast")
    log("Anvil lab reset complete.")


def cmd_status(args: argparse.Namespace) -> None:
    env = load_env_file(ROOT / ".env")
    env.update(os.environ)
    chain_file = RUN_DIR / "chain"
    chain = args.chain or (chain_file.read_text(encoding="utf-8").strip() if chain_file.is_file() else "anvil")
    rpc_url, _, _, _ = chain_config(chain, env)
    ipfs_api = env.get("IPFS_API_URL") or "http://127.0.0.1:5001"

    rpc_res = rpc_call(rpc_url, "eth_chainId")
    chain_ok = bool(rpc_res and "result" in rpc_res)
    cid = int(rpc_res["result"], 16) if chain_ok else None
    ipfs_ok, _ = http_ok(f"{ipfs_api}/api/v0/id", method="POST")
    api_ok, _ = http_ok("http://127.0.0.1:8000/health")
    web_ok, _ = http_ok("http://127.0.0.1:3000/login")

    print(f"Chain ({chain}): {'UP' if chain_ok else 'DOWN'} ({rpc_url}, chainId={cid})")
    print(f"IPFS          : {'UP' if ipfs_ok else 'DOWN'} ({ipfs_api})")
    print(f"Backend API   : {'UP' if api_ok else 'DOWN'} (http://127.0.0.1:8000/health)")
    print(f"Frontend Web  : {'UP' if web_ok else 'DOWN'} (http://127.0.0.1:3000/login)")


def cmd_seed_demo(args: argparse.Namespace) -> None:
    if not http_ok("http://127.0.0.1:8000/health", timeout=2.0)[0]:
        raise RunnerError("Backend API is not running at http://127.0.0.1:8000. Start the stack first (python run.py --bg).")
    log("Seeding demo scenario via POST http://127.0.0.1:8000/system/demo-seed ...")
    req = urllib.request.Request("http://127.0.0.1:8000/system/demo-seed", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(body).get("detail", body)
        except Exception:
            detail = body
        raise RunnerError(f"Demo seed failed (HTTP {exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RunnerError(f"Could not reach Backend API: {exc}") from exc

    counts = payload.get("counts") or {}
    summary = (
        f"{counts.get('properties', 0)} properties · "
        f"{counts.get('open_sales', 0)} open sales · "
        f"{counts.get('active_listings', 0)} active listings · "
        f"{counts.get('dividends', 0)} dividends · "
        f"{counts.get('aml_alerts', 0)} open AML alerts"
    )
    if payload.get("already_seeded"):
        log(f"Demo scenario already seeded ({summary})")
    else:
        created = ", ".join(payload.get("created") or [])
        log(f"Seeded demo properties [{created}] — {summary}")


def cmd_up(args: argparse.Namespace) -> None:
    chain = args.chain or "anvil"
    env = ensure_env_file()
    (ROOT / "backend" / "data").mkdir(parents=True, exist_ok=True)
    (ROOT / "deployments").mkdir(parents=True, exist_ok=True)
    RUN_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Check / install dependencies
    py_exe, alembic_exe, uvicorn_exe = ensure_python_venv(force_install=args.install)
    npm_exe = ensure_frontend_deps(force_install=args.install)
    ipfs_exe = ensure_kubo()
    chain_tools = check_chain_tools(chain)

    rpc_url, chain_id, deploy_json, db_url = chain_config(chain, env)
    ipfs_api = env.get("IPFS_API_URL") or "http://127.0.0.1:5001"

    # Guard against mixing chains while running
    chain_file = RUN_DIR / "chain"
    if chain_file.is_file():
        prev_chain = chain_file.read_text(encoding="utf-8").strip()
        if prev_chain and prev_chain != chain and is_pid_alive(read_pid(RUN_DIR / "api.pid")):
            raise RunnerError(
                f"Lab is already running on CHAIN={prev_chain}. Stop it first with: python run.py down --chain {prev_chain}"
            )
    chain_file.write_text(chain, encoding="utf-8")

    runtime_env = env.copy()
    runtime_env["LAB_CHAIN"] = chain
    runtime_env["CHAIN_ID"] = str(chain_id)
    runtime_env["CHAIN_RPC_URL"] = rpc_url
    runtime_env["ANVIL_RPC_URL"] = rpc_url
    runtime_env["DEPLOYMENTS_PATH"] = f"deployments/{deploy_json.name}"
    runtime_env["DATABASE_URL"] = db_url
    runtime_env["IPFS_API_URL"] = ipfs_api

    started_procs: list[tuple[str, Path, int | None]] = []

    try:
        # 2. Start Chain
        if chain == "besu":
            docker = chain_tools["docker"]
            log(f"Starting Besu QBFT 4-validator network ({rpc_url}, chainId {chain_id})")
            besu_env = runtime_env.copy()
            besu_env.setdefault("BESU_RPC_PORT", "8546")
            subprocess.run(compose_cmd(docker, "up", "-d"), env=besu_env, check=True)
            first_block: int | None = None

            def besu_producing() -> bool:
                nonlocal first_block
                c = rpc_call(rpc_url, "eth_chainId")
                if not c or int(c.get("result", "0x0"), 16) != chain_id:
                    return False
                b = rpc_call(rpc_url, "eth_blockNumber")
                if not b or "result" not in b:
                    return False
                blk = int(b["result"], 16)
                if first_block is None:
                    first_block = blk
                    return False
                return blk > first_block

            wait_until("Besu QBFT block production", besu_producing, timeout_s=180.0, interval_s=2.0)
        else:
            if rpc_call(rpc_url, "eth_chainId"):
                log(f"Anvil RPC already running at {rpc_url}")
            else:
                log(f"Starting Anvil at {rpc_url} (state: {ANVIL_STATE})")
                anvil_proc = spawn_process(
                    [
                        chain_tools["anvil"],
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8545",
                        "--chain-id",
                        "31337",
                        "--mnemonic",
                        "test test test test test test test test test test test junk",
                        "--state",
                        str(ANVIL_STATE),
                        "--state-interval",
                        "15",
                    ],
                    cwd=ROOT,
                    env=runtime_env,
                    log_path=RUN_DIR / "anvil.log",
                    pid_path=RUN_DIR / "anvil.pid",
                )
                started_procs.append(
                    ("anvil", RUN_DIR / "anvil.pid", signal.CTRL_BREAK_EVENT if IS_WIN else signal.SIGTERM)
                )
                wait_until("Anvil RPC", lambda: bool(rpc_call(rpc_url, "eth_chainId")), timeout_s=20.0, interval_s=0.3)
                if anvil_proc.poll() is not None:
                    raise RunnerError(f"Anvil exited early. Check {RUN_DIR / 'anvil.log'}")

        # 3. Deploy contracts
        deploy_contracts_if_needed(
            chain=chain,
            rpc_url=rpc_url,
            deploy_json=deploy_json,
            forge_exe=chain_tools["forge"],
            cast_exe=chain_tools["cast"],
            env=runtime_env,
        )

        # 4. Start Kubo IPFS
        ipfs_proc = init_and_start_ipfs(ipfs_exe, ipfs_api, runtime_env)
        if ipfs_proc:
            started_procs.append(("ipfs", RUN_DIR / "ipfs.pid", None))

        # 5. Alembic migrate + Seed
        log("Running database migrations (alembic upgrade head) and seed.py")
        backend_env = runtime_env.copy()
        backend_env["PYTHONPATH"] = str(ROOT / "backend")
        run_logged([alembic_exe, "upgrade", "head"], cwd=ROOT / "backend", env=backend_env)
        run_logged([py_exe, "seed.py"], cwd=ROOT / "backend", env=backend_env)

        # 6. Start Backend API (FastAPI / Uvicorn)
        if is_pid_alive(read_pid(RUN_DIR / "api.pid")) or http_ok("http://127.0.0.1:8000/health")[0]:
            log("Backend API already running at http://127.0.0.1:8000")
        else:
            log("Starting Backend API (FastAPI on http://127.0.0.1:8000)")
            spawn_process(
                [uvicorn_exe, "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
                cwd=ROOT / "backend",
                env=backend_env,
                log_path=RUN_DIR / "api.log",
                pid_path=RUN_DIR / "api.pid",
            )
            started_procs.append(("api", RUN_DIR / "api.pid", None))
            wait_until("Backend API /health", lambda: http_ok("http://127.0.0.1:8000/health")[0], timeout_s=30.0)

        # 7. Start Frontend (Next.js)
        if is_pid_alive(read_pid(RUN_DIR / "web.pid")) or http_ok("http://127.0.0.1:3000/login")[0]:
            log("Frontend already running at http://127.0.0.1:3000")
        else:
            log("Starting Frontend (Next.js on http://127.0.0.1:3000)")
            web_env = runtime_env.copy()
            web_env["NEXT_PUBLIC_API_URL"] = web_env.get("NEXT_PUBLIC_API_URL") or "http://127.0.0.1:8000"
            web_env["NEXT_PUBLIC_ANVIL_RPC"] = rpc_url
            spawn_process(
                [npm_exe, "run", "dev", "--", "--hostname", "127.0.0.1", "--port", "3000"],
                cwd=ROOT / "frontend",
                env=web_env,
                log_path=RUN_DIR / "web.log",
                pid_path=RUN_DIR / "web.pid",
            )
            started_procs.append(("frontend", RUN_DIR / "web.pid", None))
            wait_until("Frontend /login", lambda: http_ok("http://127.0.0.1:3000/login")[0], timeout_s=60.0, interval_s=1.0)

        print(
            f"\nLab is ready!\n"
            f"  Chain    : {chain} ({rpc_url}, chainId {chain_id})\n"
            f"  IPFS     : {ipfs_api}\n"
            f"  API      : http://127.0.0.1:8000/health\n"
            f"  Web      : http://127.0.0.1:3000/login\n"
            f"  Accounts : admin/lab | issuer/lab | compliance/lab | investorA/lab | investorB/lab\n"
            f"  Logs     : {RUN_DIR}\n",
            flush=True,
        )

        if args.bg:
            print("Running in background. Stop with: python run.py down", flush=True)
            return

        print("Press Ctrl+C to stop all services cleanly...", flush=True)
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\nShutting down...", flush=True)
        for label, pid_file, sig in reversed(started_procs):
            pid = read_pid(pid_file)
            if pid and is_pid_alive(pid):
                stop_pid(pid, label, graceful_sig=sig)
            pid_file.unlink(missing_ok=True)
        if chain == "besu" and "docker" in chain_tools:
            subprocess.run(compose_cmd(chain_tools["docker"], "stop"), check=False)
        chain_file.unlink(missing_ok=True)
    except Exception:
        if not args.bg:
            for label, pid_file, sig in reversed(started_procs):
                pid = read_pid(pid_file)
                if pid and is_pid_alive(pid):
                    stop_pid(pid, label, graceful_sig=sig)
                pid_file.unlink(missing_ok=True)
        raise


def probe_services(chain: str) -> dict[str, tuple[bool, str]]:
    env = load_env_file(ROOT / ".env")
    env.update(os.environ)
    rpc_url, _, _, _ = chain_config(chain, env)
    ipfs_api = env.get("IPFS_API_URL") or "http://127.0.0.1:5001"

    rpc_res = rpc_call(rpc_url, "eth_chainId")
    chain_ok = bool(rpc_res and "result" in rpc_res)
    cid = int(rpc_res["result"], 16) if chain_ok else None
    chain_detail = f"{rpc_url} (chainId={cid})" if chain_ok else rpc_url

    ipfs_ok, _ = http_ok(f"{ipfs_api}/api/v0/id", method="POST", timeout=1.5)
    api_ok, _ = http_ok("http://127.0.0.1:8000/health", timeout=1.5)
    web_ok, _ = http_ok("http://127.0.0.1:3000/login", timeout=1.5)
    return {
        "chain": (chain_ok, chain_detail),
        "ipfs": (ipfs_ok, ipfs_api),
        "api": (api_ok, "http://127.0.0.1:8000"),
        "web": (web_ok, "http://127.0.0.1:3000"),
    }


def cmd_gui(args: argparse.Namespace) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    global _LOG_SINK

    root = tk.Tk()
    root.title("RWA Real Estate Tokenization — Lab Control Panel")
    root.geometry("980x700")
    root.minsize(860, 600)
    root.configure(bg="#0f172a")

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    BG = "#0f172a"
    CARD = "#1e293b"
    BORDER = "#334155"
    TEXT = "#f8fafc"
    MUTED = "#94a3b8"
    GREEN = "#22c55e"
    RED = "#ef4444"
    BLUE = "#3b82f6"
    AMBER = "#f59e0b"

    log_queue: queue.Queue[str] = queue.Queue()
    _LOG_SINK = lambda msg: log_queue.put(msg)

    chain_file = RUN_DIR / "chain"
    initial_chain = args.chain or (chain_file.read_text(encoding="utf-8").strip() if chain_file.is_file() else "anvil")
    if initial_chain not in ("anvil", "besu"):
        initial_chain = "anvil"

    chain_var = tk.StringVar(value=initial_chain)
    busy_var = tk.BooleanVar(value=False)
    status_text_var = tk.StringVar(value="Sẵn sàng")
    log_tab_var = tk.StringVar(value="runner")

    # Header
    header = tk.Frame(root, bg=BG, padx=18, pady=14)
    header.pack(fill="x")

    title_box = tk.Frame(header, bg=BG)
    title_box.pack(side="left", fill="x", expand=True)
    tk.Label(
        title_box,
        text="RWA Real Estate Tokenization Lab",
        font=("Segoe UI", 16, "bold"),
        bg=BG,
        fg=TEXT,
    ).pack(anchor="w")
    tk.Label(
        title_box,
        text="Khởi chạy & quản lý Blockchain, IPFS, FastAPI Backend và Next.js Frontend trong 1 cửa sổ",
        font=("Segoe UI", 9),
        bg=BG,
        fg=MUTED,
    ).pack(anchor="w", pady=(2, 0))

    chain_box = tk.Frame(header, bg=BG)
    chain_box.pack(side="right")
    tk.Label(chain_box, text="Mạng Chain:", font=("Segoe UI", 9, "bold"), bg=BG, fg=MUTED).pack(side="left", padx=(0, 8))
    for label, val in [("Anvil (Local)", "anvil"), ("Besu QBFT (Docker)", "besu")]:
        tk.Radiobutton(
            chain_box,
            text=label,
            variable=chain_var,
            value=val,
            bg=BG,
            fg=TEXT,
            selectcolor=CARD,
            activebackground=BG,
            activeforeground=TEXT,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=4)

    # Status Cards
    cards_frame = tk.Frame(root, bg=BG, padx=18)
    cards_frame.pack(fill="x", pady=(0, 10))
    for i in range(4):
        cards_frame.columnconfigure(i, weight=1, uniform="cards")

    card_defs = [
        ("chain", "Blockchain RPC"),
        ("ipfs", "IPFS (Kubo)"),
        ("api", "Backend API"),
        ("web", "Frontend Web"),
    ]
    card_labels: dict[str, tuple[tk.Label, tk.Label, tk.Label]] = {}
    for idx, (key, title) in enumerate(card_defs):
        card = tk.Frame(cards_frame, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=12, pady=10)
        card.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 6, 0))
        top = tk.Frame(card, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, text=title, font=("Segoe UI", 9, "bold"), bg=CARD, fg=MUTED).pack(side="left")
        badge = tk.Label(top, text="● CHECKING", font=("Segoe UI", 8, "bold"), bg=CARD, fg=AMBER)
        badge.pack(side="right")
        detail = tk.Label(card, text="...", font=("Consolas", 8), bg=CARD, fg=TEXT, anchor="w")
        detail.pack(fill="x", pady=(6, 0))
        card_labels[key] = (badge, detail, top)

    # Action Buttons
    actions_frame = tk.Frame(root, bg=BG, padx=18, pady=4)
    actions_frame.pack(fill="x")

    action_buttons: list[tk.Button] = []

    def make_btn(parent: tk.Widget, text: str, bg: str, cmd) -> tk.Button:
        b = tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg,
            fg="#ffffff",
            activebackground=bg,
            activeforeground="#ffffff",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=7,
            cursor="hand2",
        )
        b.pack(side="left", padx=(0, 8))
        return b

    def set_busy(is_busy: bool, msg: str) -> None:
        busy_var.set(is_busy)
        status_text_var.set(msg)
        state = "disabled" if is_busy else "normal"
        for btn in action_buttons:
            btn.configure(state=state)

    def run_task(title: str, fn) -> None:
        if busy_var.get():
            return
        set_busy(True, f"Đang thực hiện: {title}...")
        log(f"--- {title} ---")

        def worker() -> None:
            err: str | None = None
            try:
                fn()
            except Exception as exc:
                err = str(exc)
            def finish() -> None:
                set_busy(False, "Sẵn sàng" if not err else f"Lỗi: {err}")
                if err:
                    log(f"[ERROR] {err}")
                    messagebox.showerror("Lỗi thực thi", err, parent=root)
                else:
                    log(f"--- Hoàn tất: {title} ---")
                refresh_status()
            root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def on_start() -> None:
        ns = argparse.Namespace(chain=chain_var.get(), bg=True, install=False)
        run_task(f"Khởi động stack ({ns.chain})", lambda: cmd_up(ns))

    def on_stop() -> None:
        ns = argparse.Namespace(chain=chain_var.get())
        run_task("Dừng toàn bộ dịch vụ", lambda: cmd_down(ns))

    def on_setup() -> None:
        ns = argparse.Namespace(chain=chain_var.get())
        run_task("Cài đặt môi trường (.venv, npm, Kubo, Foundry)", lambda: cmd_setup(ns))

    def on_reset() -> None:
        c = chain_var.get()
        if not messagebox.askyesno(
            "Xác nhận Reset Lab",
            f"Thao tác này sẽ dừng dịch vụ và XÓA toàn bộ dữ liệu state chain ({c}), database SQLite, IPFS repo và deployments.\n\nBạn có chắc chắn muốn tiếp tục?",
            parent=root,
        ):
            return
        ns = argparse.Namespace(chain=c)
        run_task(f"Reset Lab ({c})", lambda: cmd_reset(ns))

    def on_seed_demo() -> None:
        ns = argparse.Namespace(chain=chain_var.get())
        run_task("Tạo dữ liệu mẫu (3 dự án)", lambda: cmd_seed_demo(ns))

    btn_start = make_btn(actions_frame, "▶ Khởi động", "#16a34a", on_start)
    btn_stop = make_btn(actions_frame, "■ Dừng", "#dc2626", on_stop)
    btn_seed = make_btn(actions_frame, "✦ Tạo dữ liệu mẫu", "#7c3aed", on_seed_demo)
    btn_setup = make_btn(actions_frame, "⚙ Cài đặt", BLUE, on_setup)
    btn_reset = make_btn(actions_frame, "↻ Reset Lab", "#d97706", on_reset)
    action_buttons.extend([btn_start, btn_stop, btn_seed, btn_setup, btn_reset])

    # Quick Links on the right
    tk.Button(
        actions_frame,
        text="📄 API Docs",
        command=lambda: webbrowser.open("http://127.0.0.1:8000/docs"),
        bg=CARD,
        fg=TEXT,
        relief="flat",
        font=("Segoe UI", 9),
        padx=10,
        pady=7,
        cursor="hand2",
    ).pack(side="right")
    tk.Button(
        actions_frame,
        text="🌐 Mở Web App",
        command=lambda: webbrowser.open("http://127.0.0.1:3000/login"),
        bg="#2563eb",
        fg="#ffffff",
        relief="flat",
        font=("Segoe UI", 9, "bold"),
        padx=12,
        pady=7,
        cursor="hand2",
    ).pack(side="right", padx=(0, 8))

    # Lab Accounts quick bar
    acct_frame = tk.Frame(root, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=12, pady=8)
    acct_frame.pack(fill="x", padx=18, pady=(8, 8))
    tk.Label(
        acct_frame,
        text="Tài khoản Lab (Click để copy):",
        font=("Segoe UI", 8, "bold"),
        bg=CARD,
        fg=MUTED,
    ).pack(side="left", padx=(0, 8))

    def copy_creds(user: str, pw: str) -> None:
        root.clipboard_clear()
        root.clipboard_append(user)
        status_text_var.set(f"Đã copy username '{user}' (mật khẩu: {pw})")

    for role_label, u, p in [
        ("Admin", "admin", "lab"),
        ("Issuer", "issuer", "lab"),
        ("Compliance", "compliance", "lab"),
        ("Investor A", "investorA", "lab"),
        ("Investor B", "investorB", "lab"),
    ]:
        tk.Button(
            acct_frame,
            text=f"{role_label}: {u}/{p}",
            command=lambda user=u, pw=p: copy_creds(user, pw),
            bg="#0f172a",
            fg="#cbd5e1",
            relief="flat",
            font=("Consolas", 8),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side="left", padx=3)

    # Logs Panel
    log_header = tk.Frame(root, bg=BG, padx=18)
    log_header.pack(fill="x", pady=(4, 4))
    tk.Label(log_header, text="Nhật ký hoạt động (Logs):", font=("Segoe UI", 9, "bold"), bg=BG, fg=MUTED).pack(
        side="left", padx=(0, 10)
    )

    tab_files = {
        "runner": None,
        "anvil": RUN_DIR / "anvil.log",
        "ipfs": RUN_DIR / "ipfs.log",
        "api": RUN_DIR / "api.log",
        "web": RUN_DIR / "web.log",
    }
    runner_logs: list[str] = []

    log_text = tk.Text(
        root,
        bg="#020617",
        fg="#e2e8f0",
        insertbackground=TEXT,
        font=("Consolas", 9),
        relief="flat",
        wrap="word",
        state="disabled",
        padx=10,
        pady=8,
    )

    def render_log_view() -> None:
        tab = log_tab_var.get()
        log_text.configure(state="normal")
        log_text.delete("1.0", "end")
        if tab == "runner":
            log_text.insert("end", "\n".join(runner_logs[-500:]) + ("\n" if runner_logs else ""))
        else:
            p = tab_files[tab]
            if p and p.is_file():
                try:
                    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
                    log_text.insert("end", "\n".join(lines) + "\n")
                except OSError as exc:
                    log_text.insert("end", f"Không đọc được log: {exc}\n")
            else:
                log_text.insert("end", f"(Chưa có log cho {tab})\n")
        log_text.see("end")
        log_text.configure(state="disabled")

    for tab_key, tab_name in [
        ("runner", "Runner"),
        ("anvil", "Anvil"),
        ("ipfs", "IPFS"),
        ("api", "Backend API"),
        ("web", "Frontend Web"),
    ]:
        tk.Radiobutton(
            log_header,
            text=tab_name,
            variable=log_tab_var,
            value=tab_key,
            command=render_log_view,
            bg=BG,
            fg=TEXT,
            selectcolor=CARD,
            activebackground=BG,
            activeforeground=TEXT,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=4)

    def clear_logs() -> None:
        if log_tab_var.get() == "runner":
            runner_logs.clear()
        render_log_view()

    tk.Button(
        log_header,
        text="Xóa log hiển thị",
        command=clear_logs,
        bg=CARD,
        fg=MUTED,
        relief="flat",
        font=("Segoe UI", 8),
        padx=8,
        pady=3,
        cursor="hand2",
    ).pack(side="right")

    log_container = tk.Frame(root, bg=BG, padx=18, pady=4)
    log_container.pack(fill="both", expand=True)
    scroll = tk.Scrollbar(log_container, command=log_text.yview)
    scroll.pack(side="right", fill="y")
    log_text.configure(yscrollcommand=scroll.set)
    log_text.pack(in_=log_container, side="left", fill="both", expand=True)

    # Footer Status Bar
    footer = tk.Frame(root, bg=CARD, padx=18, pady=6)
    footer.pack(fill="x", side="bottom")
    tk.Label(footer, textvariable=status_text_var, font=("Segoe UI", 9), bg=CARD, fg=TEXT).pack(side="left")

    def drain_log_queue() -> None:
        added = False
        while True:
            try:
                msg = log_queue.get_nowait()
            except queue.Empty:
                break
            runner_logs.append(msg)
            if len(runner_logs) > 1000:
                del runner_logs[:200]
            added = True
        if added and log_tab_var.get() == "runner":
            render_log_view()
        root.after(150, drain_log_queue)

    status_probing = False

    def refresh_status() -> None:
        nonlocal status_probing
        if status_probing:
            return
        status_probing = True
        c = chain_var.get()

        def worker() -> None:
            try:
                res = probe_services(c)
            except Exception:
                res = {}

            def apply() -> None:
                nonlocal status_probing
                status_probing = False
                for key, (ok, detail) in res.items():
                    badge, detail_lbl, _ = card_labels[key]
                    badge.configure(text="● RUNNING" if ok else "● STOPPED", fg=GREEN if ok else RED)
                    detail_lbl.configure(text=detail)
                if log_tab_var.get() != "runner":
                    render_log_view()

            root.after(0, apply)

        threading.Thread(target=worker, daemon=True).start()

    def status_loop() -> None:
        refresh_status()
        root.after(2500, status_loop)

    def on_close() -> None:
        any_pid = any(
            is_pid_alive(read_pid(RUN_DIR / f)) for f in ("web.pid", "api.pid", "ipfs.pid", "anvil.pid")
        )
        if any_pid:
            ans = messagebox.askyesnocancel(
                "Thoát Lab Control Panel",
                "Các dịch vụ lab đang chạy.\n\n"
                "Yes: Dừng toàn bộ dịch vụ an toàn rồi thoát\n"
                "No: Giữ chạy nền và chỉ đóng cửa sổ GUI\n"
                "Cancel: Ở lại",
                parent=root,
            )
            if ans is None:
                return
            if ans is True:
                try:
                    cmd_down(argparse.Namespace(chain=chain_var.get()))
                except Exception:
                    pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    drain_log_queue()
    status_loop()
    root.mainloop()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Single-file runner for RWA Real Estate Tokenization lab")
    parser.add_argument(
        "action",
        nargs="?",
        default=None,
        choices=["up", "down", "reset", "status", "setup", "seed-demo", "gui"],
        help="Action to perform (default: up, or gui if launched without console)",
    )
    parser.add_argument(
        "-c",
        "--chain",
        default=None,
        choices=["anvil", "besu"],
        help="Blockchain backend (default: anvil for up/reset, auto-detected for down/status)",
    )
    parser.add_argument("--bg", action="store_true", help="Run services in background and exit")
    parser.add_argument("--install", action="store_true", help="Force reinstall Python and npm dependencies")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    action = args.action or ("gui" if sys.stdout is None else "up")
    try:
        if action == "gui":
            cmd_gui(args)
        elif action == "setup":
            cmd_setup(args)
        elif action == "down":
            cmd_down(args)
        elif action == "reset":
            cmd_reset(args)
        elif action == "status":
            cmd_status(args)
        elif action == "seed-demo":
            cmd_seed_demo(args)
        else:
            cmd_up(args)
        return 0
    except RunnerError as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"\nerror: command failed with exit code {exc.returncode}: {exc.cmd}", file=sys.stderr)
        return exc.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())
