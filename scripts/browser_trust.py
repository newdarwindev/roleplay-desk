"""Trust only Strix's verified leaf for its exact HTTPS host."""

import argparse
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOST = "roleplay-desk.local"
PORT = 47652
SECURITY = "/usr/bin/security"
TIMEOUT = 8
INSTALL_PROPAGATION_TIMEOUT = 3
POLL_INTERVAL = 0.2


class TrustError(RuntimeError):
    """The Strix certificate or trust operation could not be verified."""


def ca_file():
    root = Path(__file__).resolve().parents[1]
    candidates = (
        root / "server.pem",
        root / "build/server.pem",
        Path.home() / "Applications/Roleplay Desk.app/Contents/Resources/server.pem",
    )
    for path in candidates:
        if path.is_file():
            return path
    raise TrustError("The bundled Strix certificate is unavailable.")


def validate_peer(certificate, now=None):
    """Require the exact service DNS name and a currently valid leaf."""
    if not isinstance(certificate, dict):
        raise TrustError("The Strix certificate could not be read.")
    names = certificate.get("subjectAltName", ())
    if ("DNS", HOST) not in names:
        raise TrustError("The Strix certificate does not name the expected host.")
    try:
        start = ssl.cert_time_to_seconds(certificate["notBefore"])
        end = ssl.cert_time_to_seconds(certificate["notAfter"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise TrustError("The Strix certificate lifetime could not be checked.")
    instant = time.time() if now is None else now
    if start > instant or instant >= end:
        raise TrustError("The Strix certificate is outside its valid lifetime.")


def verified_leaf():
    """Fetch the endpoint leaf using only the bundled CA and exact TLS host."""
    try:
        context = ssl.create_default_context(cafile=str(ca_file()))
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Match the HTTPS client. Strix publishes an IPv4 Bonjour record;
        # an all-family lookup waits for a nonexistent IPv6 answer on macOS.
        address = socket.getaddrinfo(HOST, PORT, socket.AF_INET, socket.SOCK_STREAM)[0][
            4
        ]
        with (
            socket.create_connection(address, timeout=TIMEOUT) as raw,
            context.wrap_socket(raw, server_hostname=HOST) as connection,
        ):
            validate_peer(connection.getpeercert())
            leaf = connection.getpeercert(binary_form=True)
    except TrustError:
        raise
    except (OSError, ssl.SSLError, ValueError) as exc:
        raise TrustError("Could not verify the Strix HTTPS endpoint.") from exc
    if not leaf:
        raise TrustError("The Strix endpoint did not provide a leaf certificate.")
    return leaf


def login_keychain():
    home = Path.home().resolve()
    keychains = home / "Library/Keychains"
    path = keychains / "login.keychain-db"
    if (
        keychains.is_symlink()
        or path.is_symlink()
        or not path.is_file()
        or not keychains.resolve().is_relative_to(home)
    ):
        raise TrustError("The current user's login keychain is unavailable.")
    resolved = path.resolve()
    if not resolved.is_relative_to(keychains.resolve()):
        raise TrustError("The login keychain path is not user scoped.")
    return resolved


def security_verify(leaf, host):
    """Check macOS default user trust for one SSL hostname."""
    if host not in (HOST, "localhost"):
        raise TrustError("Refusing to verify an unexpected hostname.")
    try:
        with tempfile.TemporaryDirectory(prefix="roleplay-browser-trust-") as folder:
            cert = Path(folder) / "strix-leaf.der"
            cert.write_bytes(leaf)
            result = subprocess.run(
                [
                    SECURITY,
                    "verify-cert",
                    "-q",
                    "-p",
                    "ssl",
                    "-n",
                    host,
                    "-L",
                    "-c",
                    str(cert),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=TIMEOUT,
                check=False,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        raise TrustError("macOS certificate verification could not run.") from exc
    return result.returncode == 0


def add_leaf_trust(leaf, keychain):
    """Add only this verified leaf to the current user's host-scoped SSL trust."""
    try:
        with tempfile.TemporaryDirectory(prefix="roleplay-browser-trust-") as folder:
            cert = Path(folder) / "strix-leaf.der"
            cert.write_bytes(leaf)
            subprocess.run(
                [
                    SECURITY,
                    "add-trusted-cert",
                    "-r",
                    "trustAsRoot",
                    "-p",
                    "ssl",
                    "-s",
                    HOST,
                    "-k",
                    str(keychain),
                    str(cert),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
                check=True,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        raise TrustError("macOS could not add the scoped certificate trust.") from exc


def wait_for_host_trust(leaf):
    deadline = time.monotonic() + INSTALL_PROPAGATION_TIMEOUT
    while True:
        if security_verify(leaf, HOST):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_INTERVAL)


def ensure_trust(install=False):
    """Return whether macOS trusts the verified Strix leaf for its HTTPS host.

    Installation is attempted only when the caller explicitly passes
    ``install=True``. It uses the current user's login keychain and verifies
    that the trust setting remains limited to the Strix hostname.
    """
    if type(install) is not bool:
        raise TypeError("install must be a boolean")
    leaf = verified_leaf()
    if security_verify(leaf, HOST):
        return True
    if not install:
        return False

    keychain = login_keychain()
    localhost_before = security_verify(leaf, "localhost")
    add_leaf_trust(leaf, keychain)
    if not wait_for_host_trust(leaf):
        raise TrustError("The installed certificate did not validate for Strix.")
    if security_verify(leaf, "localhost") != localhost_before:
        raise TrustError("The installed trust was not limited to the Strix host.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument(
        "--check", action="store_true", help="check default macOS TLS trust"
    )
    modes.add_argument(
        "--install",
        action="store_true",
        help="explicitly install the host-scoped leaf trust",
    )
    args = parser.parse_args(argv)
    try:
        trusted = ensure_trust(install=args.install)
    except TrustError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if trusted:
        print("Strix HTTPS trust verified.")
        return 0
    print("Strix HTTPS trust is not installed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
