import hashlib
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
import warnings
import zipfile
from abc import abstractmethod
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

import httpx
import validators

from weaviate import exceptions
from weaviate.exceptions import WeaviateStartUpError
from weaviate.logger import logger

DEFAULT_BINARY_PATH = str(Path.home() / ".cache/weaviate-embedded/")
DEFAULT_PERSISTENCE_DATA_PATH = str(Path.home() / ".local/share/weaviate")
GITHUB_RELEASE_DOWNLOAD_URL = "https://github.com/weaviate/weaviate/releases/download/"
# Redirects to /releases/tag/<tag>. Unlike the REST API, it has no 60 requests/hour limit per IP.
GITHUB_LATEST_RELEASE_URL = "https://github.com/weaviate/weaviate/releases/latest"

DEFAULT_PORT = 8079
DEFAULT_GRPC_PORT = 50060

WEAVIATE_VERSION = "1.40.2"


def _xdg_path(env_var: str, subdir: str, default: str) -> str:
    """Return `subdir` inside the XDG base directory in `env_var`, or `default` if it is unset."""
    base = os.environ.get(env_var)
    return str(Path(base) / subdir) if base else default


@dataclass
class EmbeddedOptions:
    persistence_data_path: str = field(
        default_factory=lambda: _xdg_path(
            "XDG_DATA_HOME", "weaviate", DEFAULT_PERSISTENCE_DATA_PATH
        )
    )
    binary_path: str = field(
        default_factory=lambda: _xdg_path(
            "XDG_CACHE_HOME", "weaviate-embedded", DEFAULT_BINARY_PATH
        )
    )
    version: str = WEAVIATE_VERSION
    port: int = DEFAULT_PORT
    hostname: str = "127.0.0.1"
    additional_env_vars: Optional[Dict[str, str]] = None
    grpc_port: int = DEFAULT_GRPC_PORT


def get_random_port() -> int:
    sock = socket.socket()
    sock.bind(("", 0))
    port_num = int(sock.getsockname()[1])
    sock.close()
    return port_num


def _hold_port(held: ExitStack, port: int = 0) -> int:
    """Bind `port` (0 lets the OS choose) on a socket that stays open until `held` closes."""
    sock = held.enter_context(socket.socket())
    sock.bind(("", port))
    return int(sock.getsockname()[1])


def _hold_consecutive_ports(held: ExitStack) -> Tuple[int, int]:
    """Bind a free port and the port after it on sockets that stay open until `held` closes."""
    for _ in range(100):
        first_port = _hold_port(held)
        try:
            return first_port, _hold_port(held, first_port + 1)
        except (OSError, OverflowError):
            # The rejected first port stays held, so the OS offers a different one next.
            continue
    raise WeaviateStartUpError("Could not find two consecutive free ports for Weaviate")


def _get_server_ports() -> Tuple[int, int, int, int, int]:
    """Return free gossip, data, Raft, Raft internal RPC, and profiling ports for one instance.

    The Weaviate server requires data = gossip + 1 and, in a local cluster, Raft internal RPC =
    Raft + 1. All five ports are distinct and were free when chosen, but are released before
    returning.
    """
    with ExitStack() as held:
        gossip_port, data_port = _hold_consecutive_ports(held)
        raft_port, raft_internal_rpc_port = _hold_consecutive_ports(held)
        profiling_port = _hold_port(held)
        return gossip_port, data_port, raft_port, raft_internal_rpc_port, profiling_port


class _EmbeddedBase:
    def __init__(self, options: EmbeddedOptions) -> None:
        self.options = options
        self.grpc_port: int = options.grpc_port
        self.process: Optional[subprocess.Popen[bytes]] = None
        # Data path that held Raft state before the most recent launch, set by `start()`.
        self._existing_data_path: Optional[str] = None
        self.ensure_paths_exist()
        self.check_supported_platform()
        self._parsed_weaviate_version = ""
        # regular expression to detect a version number: v[one digit].[1-2 digits].[1-2 digits]
        # optionally there can be a "-rc/alpha/beta.[1-2 digits]"
        # nothing in front or back
        version_pattern = re.compile(
            r"^\d\.\d{1,2}\.\d{1,2}?(-rc\.\d{1,2}|-beta\.\d{1,2}|-alpha\.\d{1,2}|$)$"
        )

        valid_url = validators.url(self.options.version)
        if isinstance(valid_url, validators.ValidationError):
            valid_url = validators.url(self.options.version, simple_host=True)  # for localhost
        if valid_url:
            if not self.options.version.endswith(".tar.gz") and not self.options.version.endswith(
                ".zip"
            ):
                raise exceptions.WeaviateEmbeddedInvalidVersionError(self.options.version)

            # for GitHub urls we can parse the version from the url
            if self.options.version.startswith(GITHUB_RELEASE_DOWNLOAD_URL):
                # replace with str.removeprefix() after 3.8 has been deprecated
                self._parsed_weaviate_version = self.options.version[
                    len(GITHUB_RELEASE_DOWNLOAD_URL) :
                ].split("/")[0]
            self._download_url = self.options.version
        elif version_pattern.match(self.options.version):
            version_tag = "v" + self.options.version
            self._parsed_weaviate_version = version_tag
            self._set_download_url_from_version_tag(version_tag)
        elif self.options.version == "latest":
            response = httpx.head(GITHUB_LATEST_RELEASE_URL)
            location = response.headers.get("location", "")
            if response.status_code != 302 or "/releases/tag/" not in location:
                raise exceptions.UnexpectedStatusCodeError(
                    "get tag of latest weaviate release", response
                )
            version_tag = location.rsplit("/", 1)[-1]
            self._parsed_weaviate_version = version_tag
            self._set_download_url_from_version_tag(version_tag)
        else:
            raise exceptions.WeaviateEmbeddedInvalidVersionError(self.options.version)

    def _set_download_url_from_version_tag(self, version: str) -> None:
        if platform.system() == "Darwin":
            machine_type = "all"
            package_format = "zip"
        else:
            machine_type = platform.machine()
            if machine_type == "x86_64":
                machine_type = "amd64"
            elif machine_type == "aarch64":
                machine_type = "arm64"
            package_format = "tar.gz"

        self._download_url = (
            GITHUB_RELEASE_DOWNLOAD_URL
            + version
            + "/weaviate-"
            + version
            + "-"
            + platform.system()
            + "-"
            + machine_type
            + "."
            + package_format
        )

    def __del__(self) -> None:
        self.stop()

    def ensure_paths_exist(self) -> None:
        Path(self.options.binary_path).mkdir(parents=True, exist_ok=True)
        Path(self.options.persistence_data_path).mkdir(parents=True, exist_ok=True)

    def ensure_weaviate_binary_exists(self) -> None:
        cache_key = self._parsed_weaviate_version or self._download_url
        self._weaviate_binary_path = Path(
            self.options.binary_path,
            "weaviate-"
            + self._parsed_weaviate_version
            + "-"
            + str(hashlib.sha256(cache_key.encode("utf-8")).hexdigest()),
        )
        if not self._weaviate_binary_path.exists():
            logger.info(
                f"Binary {self.options.binary_path} did not exist. Downloading binary from {self._download_url}"
            )
            if self._download_url.endswith(".tar.gz"):
                tar_filename = Path(self.options.binary_path, "tmp_weaviate.tgz")
                urllib.request.urlretrieve(self._download_url, tar_filename)
                with tarfile.open(tar_filename) as binary_tar:
                    binary_tar.extract("weaviate", path=Path(self.options.binary_path))
                tar_filename.unlink()
            else:
                assert self._download_url.endswith(".zip")
                zip_filename = Path(self.options.binary_path, "tmp_weaviate.zip")
                urllib.request.urlretrieve(self._download_url, zip_filename)
                with zipfile.ZipFile(zip_filename, "r") as zip_ref:
                    zip_ref.extract("weaviate", path=Path(self.options.binary_path))

            (Path(self.options.binary_path) / "weaviate").rename(self._weaviate_binary_path)

            # Ensuring weaviate binary is executable
            self._weaviate_binary_path.chmod(
                self._weaviate_binary_path.stat().st_mode | stat.S_IEXEC
            )

    def wait_till_listening(self) -> None:
        seconds = 30
        sleep_interval = 0.1
        retries = int(seconds / sleep_interval)
        while self.is_listening() is False and retries > 0:
            time.sleep(sleep_interval)
            retries -= 1
        if retries == 0:
            raise WeaviateStartUpError(
                f"Embedded DB did not start listening on port {self.options.port} within {seconds} seconds"
            )

    @staticmethod
    def check_supported_platform() -> None:
        if sys.platform == "emscripten":
            # without this check the port probe below "succeeds" under Emscripten's fake
            # sockets and wrongly reports that Weaviate is already running
            raise WeaviateStartUpError(
                "Embedded Weaviate is not supported under WebAssembly/Pyodide: it spawns a "
                "local Weaviate subprocess, and processes are unavailable in the browser. "
                "Connect to a remote Weaviate instance instead."
            )
        if platform.system() in ["Windows"]:
            raise WeaviateStartUpError(
                f"""{platform.system()} is not supported with EmbeddedDB. Please upvote this feature request if you want
                 this: https://github.com/weaviate/weaviate/issues/3315"""  # noqa: E231
            )

    def stop(self) -> None:
        if self.process is not None:
            try:
                self.process.terminate()
                self.process.wait()
            except ProcessLookupError:
                logger.info(
                    f"""Tried to stop embedded weaviate process {self.process.pid}. Process was not found. So not doing
                    anything"""
                )
            self.process = None

    def ensure_running(self) -> None:
        if self.is_listening() is False:
            logger.info(
                f"Embedded weaviate wasn't listening on ports http:{self.options.port} & grpc:{self.options.grpc_port}, so starting embedded weaviate again"
            )
            self.start()

    def start(self) -> None:
        self.ensure_weaviate_binary_exists()
        my_env = os.environ.copy()

        my_env.setdefault("AUTHENTICATION_ANONYMOUS_ACCESS_ENABLED", "true")
        my_env.setdefault("QUERY_DEFAULTS_LIMIT", "20")
        my_env.setdefault("PERSISTENCE_DATA_PATH", self.options.persistence_data_path)
        # Weaviate exits at startup if any of its ports is taken, so every port is checked rather
        # than assumed free because it follows a random one. Distinct ports also keep the Raft
        # port off the data port, which breaks backups. With CLUSTER_IN_LOCALHOST, the server
        # ignores RAFT_INTERNAL_RPC_PORT when dialing and uses the Raft port + 1
        # (cluster/resolver/rpc.go), so _get_server_ports() returns that pair.
        (
            gossip_bind_port,
            data_bind_port,
            raft_port,
            raft_internal_rpc_port,
            profiling_port,
        ) = _get_server_ports()
        my_env.setdefault("PROFILING_PORT", str(profiling_port))
        my_env.setdefault("CLUSTER_GOSSIP_BIND_PORT", str(gossip_bind_port))
        my_env.setdefault("CLUSTER_DATA_BIND_PORT", str(data_bind_port))
        my_env.setdefault("GRPC_PORT", str(self.grpc_port))
        my_env.setdefault("RAFT_BOOTSTRAP_EXPECT", str(1))
        my_env.setdefault("CLUSTER_IN_LOCALHOST", str(True))
        my_env.setdefault("RAFT_PORT", str(raft_port))
        my_env.setdefault("RAFT_INTERNAL_RPC_PORT", str(raft_internal_rpc_port))

        my_env.setdefault(
            "ENABLE_MODULES",
            "text2vec-openai,text2vec-cohere,text2vec-huggingface,ref2vec-centroid,generative-openai,qna-openai,"
            "reranker-cohere",
        )

        # have a deterministic hostname in case of changes in the network name.
        # This allows to run multiple parallel instances
        cluster_hostname = f"Embedded_at_{self.options.port}"
        my_env.setdefault("CLUSTER_HOSTNAME", cluster_hostname)
        my_env.setdefault("RAFT_JOIN", f"{cluster_hostname}:{raft_port}")

        if self.options.additional_env_vars is not None:
            my_env.update(self.options.additional_env_vars)

        # Read the path from the final environment, which may override the option. Check before
        # launching, because Weaviate creates `raft/` during its own startup.
        data_path = my_env["PERSISTENCE_DATA_PATH"]
        has_raft_state = os.path.isdir(os.path.join(data_path, "raft"))
        self._existing_data_path = data_path if has_raft_state else None

        # filter warning about running processes.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            process = subprocess.Popen(
                [
                    f"{self._weaviate_binary_path}",
                    "--host",
                    self.options.hostname,
                    "--port",
                    str(self.options.port),
                    "--scheme",
                    "http",
                    "--read-timeout=600s",
                    "--write-timeout=600s",
                ],
                env=my_env,
            )
            self.process = process
        logger.info(f"Started {self.options.binary_path}: process ID {self.process.pid}")
        self.wait_till_listening()

    def existing_data_hint(self) -> Optional[str]:
        """Return a hint to append to a startup timeout, or None if the hint does not apply.

        The hint applies when the data path held data before the most recent `start()`. Weaviate
        uses the HTTP port as its node name, so data created with a different `port` blocks
        startup. The client cannot tell which port created the data, so the hint names it as a
        possible cause.
        """
        if self._existing_data_path is None:
            return None
        return (
            f"The data path `{self._existing_data_path}` already holds data, which may have been "
            "created with a different `port`. To run a separate instance, pass a different "
            "`persistence_data_path` and ports. To use the existing data, pass the `port` it was "
            "created with."
        )

    @abstractmethod
    def is_listening(self) -> bool:
        raise NotImplementedError()


class EmbeddedV3(_EmbeddedBase):
    def is_listening(self) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.connect((self.options.hostname, self.options.port))
            return True
        except (socket.error, ConnectionRefusedError):
            return False
        finally:
            s.close()

    def start(self) -> None:
        if self.is_listening():
            logger.info(f"embedded weaviate is already listening on port {self.options.port}")
            return
        super().start()


EmbeddedDB = EmbeddedV3  # needed for BC from v3 -> v4


class EmbeddedV4(_EmbeddedBase):
    def is_listening(self) -> bool:
        up = self.__is_listening()
        return up[0] and up[1]

    def __is_listening(self) -> Tuple[bool, bool]:
        http_listening, grpc_listening = False, False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.connect((self.options.hostname, self.options.port))
                http_listening = True
            except (socket.error, ConnectionRefusedError):
                pass
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.connect((self.options.hostname, self.grpc_port))
                grpc_listening = True
            except (socket.error, ConnectionRefusedError):
                pass
        return (http_listening, grpc_listening)

    def start(self) -> None:
        up = self.__is_listening()
        if up[0] and up[1]:
            raise WeaviateStartUpError(
                f"Embedded DB did not start because processes are already listening on ports http:{self.options.port} and grpc:{self.grpc_port}"
                f"use weaviate.connect_to_local(port={self.options.port}, grpc_port={self.options.grpc_port}) to connect to the existing instance"
            )
        elif up[0] and not up[1]:
            raise WeaviateStartUpError(
                f"Embedded DB did not start because a process is already listening on port http:{self.options.port}"
                "look for another free port for the HTTP connection to you embedded instance"
            )
        elif up[1] and not up[0]:
            raise WeaviateStartUpError(
                f"Embedded DB did not start because a process is already listening on port grpc:{self.grpc_port}"
                "look for another free port for the gRPC connection to your embedded instance"
            )
        super().start()
