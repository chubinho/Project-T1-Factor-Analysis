import json
import ssl
import unittest
from unittest.mock import Mock, MagicMock
from urllib.error import HTTPError

from factor_analysis.mai_provider import MAIProvider, NoRedirect
from factor_analysis.portfolio_assistant import select_ids


class MAIProviderTests(unittest.TestCase):
    def setUp(self):
        self.provider = MAIProvider("test-key")
        self.facts = [{"id": "curve", "text": "Вклад кривой +3 ₽", "source": "comparison.curve"}]

    def reply(self, selection):
        response = Mock()
        response.read.return_value = json.dumps({"choices": [{"message": {
            "content": json.dumps(selection)}}]}).encode()
        self.provider.opener = MagicMock()
        self.provider.opener.open.return_value.__enter__.return_value = response

    def test_request_and_verified_fact_selection(self):
        self.reply({"fact_ids": ["curve"]})
        self.assertEqual(select_ids(self.provider, "Почему?", self.facts), ["curve"])
        request = self.provider.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api-ai.mai.ru/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "qwen3.8-flash-next")
        self.assertEqual(json.loads(payload["messages"][1]["content"])["facts"], self.facts)

    def test_rejects_invented_fact_and_extra_fields(self):
        for selection in ({"fact_ids": ["invented"]}, {"fact_ids": ["curve"], "answer": "99"},
                          {"fact_ids": "curve"}, []):
            self.reply(selection)
            with self.assertRaises(ValueError):
                select_ids(self.provider, "Почему?", self.facts)

    def test_tls_and_configuration(self):
        self.assertTrue(self.provider.context.check_hostname)
        self.assertEqual(self.provider.context.verify_mode, ssl.CERT_REQUIRED)
        for url in ("http://api-ai.mai.ru/v1", "https://user:password@example.org/v1"):
            with self.assertRaises(ValueError):
                MAIProvider("test-key", base_url=url)
        with self.assertRaises(ValueError):
            MAIProvider(None)
        with self.assertRaises(ValueError):
            NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example")

    def test_remote_errors_do_not_expose_secrets(self):
        self.provider.opener.open = Mock(side_effect=HTTPError(
            self.provider.url, 401, "test-key private details", {}, None))
        with self.assertRaisesRegex(OSError, "^API МАИ: HTTP 401$"):
            self.provider.select("Почему?", self.facts)


if __name__ == "__main__":
    unittest.main()
