import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from folio.bootstrap import assemble
from folio.web import build


class PersonalDeployment(unittest.TestCase):
    def test_callback_uses_published_port_and_automatic_jobs_stay_off(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "FOLIO_PUBLIC_PORT": "18765", "FOLIO_AUTOMATION_DISABLED": "1"
        }):
            library = assemble(Path(temp), "sqlite:///" + str(Path(temp) / "test.db"))
            self.addCleanup(library.catalog.close)
            library.ai_once = Mock(return_value=False)
            headers = {"X-Folio": "1"}
            with TestClient(build(library, Path(temp) / "auth"), base_url="http://127.0.0.1:18765") as client:
                auth = client.post("/api/account/connect", headers=headers).json()
                callback = parse_qs(urlsplit(auth["url"]).query)["redirect_uri"]
                self.assertEqual(callback, ["http://127.0.0.1:18765/auth/callback"])
                response = client.post("/api/automation", json={"enabled": True}, headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertFalse(client.get("/api/automation").json()["enabled"])
                library.ai_once.assert_not_called()
