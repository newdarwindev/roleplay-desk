import contextlib
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, call, patch

from scripts import browser_trust


def cert_dates(start, end):
    return {
        "subjectAltName": (("DNS", browser_trust.HOST), ("DNS", "localhost")),
        "notBefore": time.strftime("%b %d %H:%M:%S %Y GMT", time.gmtime(start)),
        "notAfter": time.strftime("%b %d %H:%M:%S %Y GMT", time.gmtime(end)),
    }


class BrowserTrustTests(unittest.TestCase):
    def test_peer_requires_exact_host_and_active_lifetime(self):
        now = time.time()
        browser_trust.validate_peer(cert_dates(now - 60, now + 600), now=now)
        wrong_name = cert_dates(now - 60, now + 600)
        wrong_name["subjectAltName"] = (("DNS", "localhost"),)
        with self.assertRaises(browser_trust.TrustError):
            browser_trust.validate_peer(wrong_name, now=now)
        with self.assertRaises(browser_trust.TrustError):
            browser_trust.validate_peer(cert_dates(now - 600, now - 60), now=now)
        with self.assertRaises(browser_trust.TrustError):
            browser_trust.validate_peer(cert_dates(now + 60, now + 600), now=now)

    def test_verified_leaf_uses_bundled_ca_and_exact_tls_host(self):
        now = time.time()
        context = MagicMock()
        context.minimum_version = browser_trust.ssl.TLSVersion.TLSv1_2
        connection = Mock()
        connection.getpeercert.return_value = cert_dates(now - 60, now + 600)
        connection.getpeercert.side_effect = [
            cert_dates(now - 60, now + 600),
            b"verified DER leaf",
        ]
        context.wrap_socket.return_value.__enter__.return_value = connection
        raw = MagicMock()
        raw.__enter__.return_value = raw
        with (
            patch.object(browser_trust, "ca_file", return_value="/bundle/server.pem"),
            patch.object(
                browser_trust.ssl, "create_default_context", return_value=context
            ) as tls,
            patch.object(
                browser_trust.socket,
                "getaddrinfo",
                return_value=[
                    (None, None, None, None, ("192.0.2.1", browser_trust.PORT))
                ],
            ) as resolve,
            patch.object(
                browser_trust.socket, "create_connection", return_value=raw
            ) as connect,
        ):
            self.assertEqual(browser_trust.verified_leaf(), b"verified DER leaf")
        tls.assert_called_once_with(cafile="/bundle/server.pem")
        self.assertGreaterEqual(
            context.minimum_version, browser_trust.ssl.TLSVersion.TLSv1_2
        )
        resolve.assert_called_once_with(
            browser_trust.HOST,
            browser_trust.PORT,
            browser_trust.socket.AF_INET,
            browser_trust.socket.SOCK_STREAM,
        )
        connect.assert_called_once_with(
            ("192.0.2.1", browser_trust.PORT), timeout=browser_trust.TIMEOUT
        )
        context.wrap_socket.assert_called_once_with(
            raw, server_hostname=browser_trust.HOST
        )

    @patch.object(browser_trust, "verified_leaf", return_value=b"leaf")
    @patch.object(browser_trust, "security_verify")
    def test_check_never_installs(self, verify, _leaf):
        verify.return_value = False
        self.assertFalse(browser_trust.ensure_trust())
        verify.assert_called_once_with(b"leaf", browser_trust.HOST)

    def test_login_keychain_is_limited_to_users_library(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            keychains = home / "Library/Keychains"
            keychains.mkdir(parents=True)
            keychain = keychains / "login.keychain-db"
            keychain.write_bytes(b"fixture")
            with patch.object(browser_trust.Path, "home", return_value=home):
                self.assertEqual(browser_trust.login_keychain(), keychain.resolve())

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            keychains = home / "Library/Keychains"
            keychains.mkdir(parents=True)
            keychain = keychains / "login.keychain-db"
            outside = home / "system.keychain"
            outside.write_bytes(b"fixture")
            keychain.symlink_to(outside)
            with (
                patch.object(browser_trust.Path, "home", return_value=home),
                self.assertRaises(browser_trust.TrustError),
            ):
                browser_trust.login_keychain()

    @patch.object(browser_trust, "verified_leaf", return_value=b"leaf")
    @patch.object(
        browser_trust, "login_keychain", return_value="/user/login.keychain-db"
    )
    @patch.object(browser_trust, "add_leaf_trust")
    @patch.object(
        browser_trust, "security_verify", side_effect=[False, False, True, False]
    )
    def test_explicit_install_is_login_keychain_and_host_scoped(
        self, verify, add, _keychain, _leaf
    ):
        self.assertTrue(browser_trust.ensure_trust(install=True))
        add.assert_called_once_with(b"leaf", "/user/login.keychain-db")
        self.assertEqual(
            verify.call_args_list,
            [
                call(b"leaf", browser_trust.HOST),
                call(b"leaf", "localhost"),
                call(b"leaf", browser_trust.HOST),
                call(b"leaf", "localhost"),
            ],
        )

    @patch.object(browser_trust, "verified_leaf", return_value=b"leaf")
    @patch.object(
        browser_trust, "login_keychain", return_value="/user/login.keychain-db"
    )
    @patch.object(browser_trust, "add_leaf_trust")
    @patch.object(
        browser_trust, "security_verify", side_effect=[False, False, True, True]
    )
    def test_rejects_broadened_host_trust(self, _verify, add, _keychain, _leaf):
        with self.assertRaises(browser_trust.TrustError):
            browser_trust.ensure_trust(install=True)
        add.assert_called_once()

    @patch.object(browser_trust, "verified_leaf", return_value=b"leaf")
    @patch.object(
        browser_trust, "login_keychain", return_value="/user/login.keychain-db"
    )
    @patch.object(browser_trust, "add_leaf_trust")
    @patch.object(
        browser_trust,
        "security_verify",
        side_effect=[False, False, False, False, True, False],
    )
    @patch.object(browser_trust.time, "sleep")
    def test_install_waits_for_keychain_trust_to_propagate(
        self, sleep, verify, _add, _keychain, _leaf
    ):
        self.assertTrue(browser_trust.ensure_trust(install=True))
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(verify.call_count, 6)

    @patch.object(browser_trust.subprocess, "run")
    def test_install_command_uses_scoped_user_trust(self, run):
        run.return_value = Mock(returncode=0)
        browser_trust.add_leaf_trust(b"leaf", "/user/login.keychain-db")
        args = run.call_args.args[0]
        self.assertEqual(args[:2], [browser_trust.SECURITY, "add-trusted-cert"])
        self.assertIn("trustAsRoot", args)
        self.assertIn("ssl", args)
        self.assertIn(browser_trust.HOST, args)
        self.assertIn("/user/login.keychain-db", args)
        self.assertNotIn("-d", args)
        self.assertTrue(run.call_args.kwargs["check"])
        self.assertEqual(run.call_args.kwargs["timeout"], 120)

    @patch.object(browser_trust.subprocess, "run")
    def test_default_verification_is_local_and_hostname_scoped(self, run):
        run.return_value = Mock(returncode=0)
        self.assertTrue(browser_trust.security_verify(b"leaf", browser_trust.HOST))
        args = run.call_args.args[0]
        self.assertIn("-n", args)
        self.assertIn(browser_trust.HOST, args)
        self.assertIn("-L", args)
        self.assertIn("ssl", args)
        self.assertNotIn("-k", args)
        self.assertNotIn("-r", args)
        self.assertEqual(run.call_args.kwargs["timeout"], browser_trust.TIMEOUT)

    def test_cli_requires_an_explicit_mode(self):
        with patch.object(browser_trust, "ensure_trust", return_value=True) as ensure:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(browser_trust.main(["--check"]), 0)
                ensure.assert_called_once_with(install=False)
                self.assertEqual(browser_trust.main(["--install"]), 0)
                ensure.assert_called_with(install=True)
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                browser_trust.main([])


if __name__ == "__main__":
    unittest.main()
