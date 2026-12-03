import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import core  # noqa: E402


class FmtResultsTests(unittest.TestCase):
    def test_normal(self):
        out = core.fmt_results([{"title": " T ", "url": "https://example.com", "content": "c", "engines": ["a", "b"]}])
        self.assertEqual(out.splitlines(), ["[1] T", "    https://example.com", "    c", "    [a,b]"])

    def test_urls_only(self):
        out = core.fmt_results([{"url": "https://a"}, {"url": "https://b"}], urls_only=True)
        self.assertEqual(out, "https://a\nhttps://b")

    def test_missing_fields(self):
        out = core.fmt_results([{}])
        self.assertEqual(out, "[1]")


class EnvTests(unittest.TestCase):
    def test_search_url_trailing_slash(self):
        with mock.patch.dict(os.environ, {"SEARXNG_URL": "http://x:1/"}):
            self.assertEqual(core._search_url(), "http://x:1/search")

    def test_search_url_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(core._search_url(), "http://localhost:8080/search")

    def test_provider_default_and_case(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(core._get_search_provider(), "searxng")
        with mock.patch.dict(os.environ, {"SEARCH_PROVIDER": "TAVILY"}):
            self.assertEqual(core._get_search_provider(), "tavily")


def _proc(rc=0, out="", err=""):
    return mock.Mock(returncode=rc, stdout=out, stderr=err)


class SearchTests(unittest.TestCase):
    def test_valid_json_truncates(self):
        body = '{"results": [{"url": "1"}, {"url": "2"}, {"url": "3"}]}'
        with mock.patch("subprocess.run", return_value=_proc(out=body)):
            self.assertEqual(len(core.search("q", num=2)), 2)

    def test_html_raises(self):
        with mock.patch("subprocess.run", return_value=_proc(out="<html>nope</html>")):
            with self.assertRaises(RuntimeError) as cm:
                core.search("q")
        self.assertIn("did not return JSON", str(cm.exception))

    def test_curl_failure(self):
        with mock.patch("subprocess.run", return_value=_proc(rc=7, err="connection refused")):
            with self.assertRaises(RuntimeError) as cm:
                core.search("q")
        self.assertIn("curl failed", str(cm.exception))


class TavilyTests(unittest.TestCase):
    def test_missing_key(self):
        fake = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"tavily": fake}):
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError) as cm:
                    core.tavily_search("q")
        self.assertIn("TAVILY_API_KEY", str(cm.exception))


class SpecStreamTests(unittest.TestCase):
    OK = (
        '{"data": {"sources": ['
        '{"url": "https://a", "title": "A", "snippet": "s", "published": "2026-01-02", "highlights": ["x"]},'
        '{"url": "https://b", "title": "B", "snippet": "", "published": null, "highlights": ["h1", "h2"]},'
        '{"title": "no url"}'
        ']}}'
    )

    def _run(self, out, rc=0, env=None, **kw):
        env = {"SPECSTREAM_API_KEY": "k"} if env is None else env
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("subprocess.run", return_value=_proc(rc=rc, out=out)) as run:
                return core.specstream_search("q", **kw), run

    def test_missing_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError) as cm:
                core.specstream_search("q")
        self.assertIn("SPECSTREAM_API_KEY", str(cm.exception))

    def test_reads_sources_inside_data(self):
        results, _ = self._run(self.OK + "\n200")
        self.assertEqual([r["url"] for r in results], ["https://a", "https://b"])
        self.assertEqual(results[0], {"title": "A", "url": "https://a", "content": "s", "published": "2026-01-02"})
        self.assertEqual(results[1]["content"], "h1 h2")
        self.assertIsNone(results[1]["published"])

    def test_top_level_sources_ignored(self):
        results, _ = self._run('{"sources": [{"url": "https://a"}]}\n200')
        self.assertEqual(results, [])

    def test_request_and_key_not_in_argv(self):
        _, run = self._run(self.OK + "\n200", num=50)
        argv = run.call_args[0][0]
        url = argv[-1]
        self.assertTrue(url.startswith("https://api.specstream.ai/v1/web-search?"))
        self.assertIn("num=20", url)
        self.assertIn("speed=fast", url)
        self.assertFalse(any("Bearer" in a for a in argv))
        self.assertEqual(run.call_args[1]["input"], "Authorization: Bearer k\n")

    def test_error_message_surfaced(self):
        body = '{"error": {"code": "insufficient_credit", "message": "Out of credit", "details": {}}}'
        with self.assertRaises(RuntimeError) as cm:
            self._run(body + "\n402")
        self.assertIn("Out of credit", str(cm.exception))
        self.assertIn("402", str(cm.exception))

    def test_non_json(self):
        with self.assertRaises(RuntimeError) as cm:
            self._run("<html>bad gateway</html>\n502")
        self.assertIn("without JSON", str(cm.exception))

    def test_curl_failure(self):
        with self.assertRaises(RuntimeError) as cm:
            self._run("", rc=28)
        self.assertIn("curl failed", str(cm.exception))

    def test_provider_switch(self):
        with mock.patch.dict(os.environ, {"SEARCH_PROVIDER": "SpecStream"}):
            self.assertEqual(core._get_search_provider(), "specstream")


if __name__ == "__main__":
    unittest.main()
