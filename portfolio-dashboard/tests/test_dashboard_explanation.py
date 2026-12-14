"""Проверки протокола объяснений без обращения к API."""
import unittest
from unittest.mock import Mock

from factor_analysis.portfolio_assistant import explain


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        self.provider = Mock()
        self.provider.verify.return_value = True
        self.payload = {
            "question": "А что с кривой?",
            "history": ["Почему изменился PV?"],
            "facts": [{"id": "curve", "text": "Кривая: -50 ₽", "source": "components.curve"}],
        }

    def answer(self, text="Кривая снизила PV.", refs=None):
        self.provider.explain.return_value = {
            "blocks": [{"text": text, "refs": ["curve"] if refs is None else refs}]}
        return explain(self.provider, self.payload)

    def test_follow_up_with_evidence(self):
        self.assertEqual(self.answer()["blocks"][0]["refs"], ["curve"])
        self.assertEqual(self.provider.explain.call_args.args[-1], self.payload["history"])
        self.assertEqual(self.provider.verify.call_args.args[1], {"curve": self.payload["facts"][0]})

    def test_untrusted_amounts_and_sources(self):
        for text, refs in [("Рост 500", ["curve"]), ("Рост", []), ("Рост", ["other"])]:
            with self.subTest(text=text, refs=refs), self.assertRaises(ValueError):
                self.answer(text, refs)
        self.provider.verify.assert_not_called()

    def test_refused_interpretation(self):
        self.provider.verify.return_value = False
        with self.assertRaises(ValueError):
            self.answer("Кривая увеличила PV.")

    def test_missing_information(self):
        self.provider.explain.return_value = {"blocks": []}
        self.assertEqual(explain(self.provider, self.payload), {"blocks": []})
        self.provider.verify.assert_not_called()
