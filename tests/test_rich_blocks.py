import unittest
from rich_blocks import blocks_for
from launcher import missing_config

class RichBlocksTests(unittest.TestCase):
    def test_buttons_are_native_blocks(self):
        rows = [[{"text":"Play","callback_data":"m_resume","style":"success"},
                 {"text":"Stop","callback_data":"m_stop","style":"danger"}],
                [{"text":"Support","url":"https://t.me/YashProjectSupportBot","style":"primary"}]]
        blocks = blocks_for("YASH MUSIC", ["Welcome"], rows)
        self.assertEqual([b["type"] for b in blocks], ["heading","divider","paragraph","buttons","buttons"])
        self.assertEqual(blocks[-2]["buttons"][1]["callback_data"],"m_stop")
        self.assertEqual(blocks[-2]["buttons"][1]["style"],"danger")
    def test_setup_missing_configuration(self):
        self.assertIn("BOT_TOKEN",missing_config({}))
        self.assertEqual(missing_config({"BOT_TOKEN":"123:abc","API_ID":"1","API_HASH":"test",
        "STRING_SESSION":"test","MONGO_DB_URI":"mongodb://example.invalid","OWNER_ID":"1"}),[])
