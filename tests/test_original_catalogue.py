import unittest
from unittest.mock import AsyncMock, patch
import youtube

RECORD = {"id":"fixture_01","name":"Original sample","duration":120,"explicitContent":False,
          "artists":{"primary":[{"name":"Fixture author"}]},
          "image":[{"url":"https://c.saavncdn.com/fixture.jpg"}],
          "downloadUrl":[{"quality":"96kbps","url":"https://aac.saavncdn.com/fixture-low.mp4"},
                         {"quality":"320kbps","url":"https://aac.saavncdn.com/fixture-high.mp4"},
                         {"quality":"999kbps","url":"https://localhost/unsafe"}]}

class OriginalCatalogueTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_uses_existing_api(self):
        with patch.object(youtube,"_original_json",new=AsyncMock(return_value={"results":[RECORD]})) as req:
            result=await youtube.search_track("Original sample")
            self.assertEqual(result["id"],"fixture_01")
            self.assertEqual(result["duration"],"2:00")
            req.assert_awaited_once_with("/search/songs",{"query":"Original sample","page":0,"limit":1})
    async def test_resolves_highest_allowed_quality(self):
        with patch.object(youtube,"_original_json",new=AsyncMock(return_value=[RECORD])) as req:
            self.assertEqual(await youtube.get_stream_url("fixture_01"),"https://aac.saavncdn.com/fixture-high.mp4")
            req.assert_awaited_once_with("/songs/fixture_01")
    async def test_public_domain_fallback(self):
        with patch.object(youtube,"_original_json",new=AsyncMock(side_effect=youtube.DownloadError())), patch.object(youtube,"search_commons",new=AsyncMock(return_value=[{"id":"commons:42"}])):
            self.assertEqual((await youtube.search_track("test"))["id"],"commons:42")
    def test_explicit_rejected(self):
        self.assertIsNone(youtube.parse_original_track({**RECORD,"explicitContent":True}))
        with self.assertRaises(youtube.DownloadError):
            youtube.pick_stream({**RECORD,"explicitContent":True},"fixture_01")
    def test_untrusted_urls_rejected(self):
        for url in ("http://aac.saavncdn.com/x","https://aac.saavncdn.com@localhost/x","https://aac.saavncdn.com.evil.example/x","https://aac.saavncdn.com:8443/x"):
            with self.assertRaises(youtube.DownloadError):
                youtube.pick_stream({**RECORD,"downloadUrl":[{"quality":"320kbps","url":url}]},"fixture_01")
