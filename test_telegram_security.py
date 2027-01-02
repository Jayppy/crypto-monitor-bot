import unittest

from telegram_security import parse_allowed_user_ids, is_authorized_user


class TelegramSecurityTests(unittest.TestCase):
    def test_parses_comma_separated_numeric_user_ids(self):
        self.assertEqual(parse_allowed_user_ids("12345, 67890,12345"), frozenset({12345, 67890}))

    def test_empty_allowlist_denies_everyone(self):
        allowed = parse_allowed_user_ids("")
        self.assertFalse(is_authorized_user(12345, allowed))

    def test_invalid_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            parse_allowed_user_ids("12345,not-an-id")

    def test_authorization_requires_exact_numeric_id(self):
        allowed = parse_allowed_user_ids("12345")
        self.assertTrue(is_authorized_user(12345, allowed))
        self.assertFalse(is_authorized_user(12346, allowed))
        self.assertFalse(is_authorized_user(None, allowed))


if __name__ == "__main__":
    unittest.main(verbosity=2)
