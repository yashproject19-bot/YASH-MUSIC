import unittest
from youtube import parse_page, get_stream_url, DownloadError

def page(license="Public domain", host="upload.wikimedia.org"):
    return {"pageid":42,"title":"File:Public recording.ogg","imageinfo":[{"url":"https://"+host+"/wikipedia/commons/a/ab/recording.ogg","descriptionurl":"https://commons.wikimedia.org/wiki/File:Public_recording.ogg","mime":"audio/ogg","mediatype":"SOUND","size":15000,"duration":120,"extmetadata":{"LicenseShortName":{"value":license}}}]}

class AudioCatalogueTests(unittest.IsolatedAsyncioTestCase):
    def test_allowed(self):
        self.assertEqual(parse_page(page())["id"],"commons:42")
        self.assertEqual(parse_page(page("CC0"))["duration"],"2:00")
    def test_denied(self):
        self.assertIsNone(parse_page(page("All rights reserved")))
        self.assertIsNone(parse_page(page(host="localhost")))
        p=page();p["imageinfo"][0]["extmetadata"]["Restrictions"]={"value":"restricted"}
        self.assertIsNone(parse_page(p))
    async def test_no_arbitrary_urls(self):
        with self.assertRaises(DownloadError):
            await get_stream_url("https://example.org/file.mp3")
