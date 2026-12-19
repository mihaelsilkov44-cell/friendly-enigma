import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import vk_post as app


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.args = SimpleNamespace(publish=True, max_posts=2, allow_personal=False,
                                    delay_min=8, delay_max=15)

    def test_links(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "list"
            path.write_text("\ufeff# test\nhttps://m.vk.com/club12?x\n-12\npublic12\nName")
            self.assertEqual(app.groups(path), ["12", "name"])
            path.write_text("https://example.org/club12")
            with self.assertRaises(ValueError):
                app.groups(path)

    @patch("vk_post.request", side_effect=AssertionError)
    def test_offline(self, request):
        self.assertEqual(app.main(["groups.example.txt", "--text-file", "post.example.txt"]), 0)

    @patch("vk_post.vk")
    def test_personal(self, api):
        api.side_effect = [app.VkError(214, ""), app.VkError(214, ""), {"post_id": 7}]
        with self.assertRaises(app.VkError):
            app.send(1, "test", None, False)
        self.assertEqual(app.send(1, "test", None, True)[1], 7)
        self.assertEqual(api.call_args.kwargs["from_group"], 0)

    @patch("vk_post.vk")
    def test_history(self, api):
        group = {"groups": [{"id": 1, "name": "one"}]}
        api.side_effect = [group, {"post_id": 7}, group, group]
        app.run(self.args, ["1", "one"], "test", None, self.db)
        app.run(self.args, ["1"], "test", None, self.db)
        self.assertEqual(api.call_count, 4)
        self.assertIn("wall-1_7", self.db.execute("SELECT status FROM posts").fetchone()[0])

    @patch("vk_post.vk")
    def test_captcha_upload(self, api):
        api.side_effect = [[{"id": 1, "name": "one"}], app.VkError(14, "captcha")]
        self.assertEqual(app.run(self.args, ["1", "2"], "test", ("png", b"x"), self.db), 1)
        self.assertEqual(api.call_count, 2)

    @patch("vk_post.vk")
    def test_timeout(self, api):
        group = [{"id": 1, "name": "one"}]
        api.side_effect = [group, RuntimeError("timeout"), group]
        with self.assertRaises(RuntimeError):
            app.run(self.args, ["1"], "test", None, self.db)
        app.run(self.args, ["1"], "test", None, self.db)
        self.assertEqual(api.call_count, 3)

    @patch("vk_post.request", return_value={"photo": "p", "hash": "h", "server": 1})
    @patch("vk_post.vk")
    def test_photo(self, api, request):
        api.side_effect = [{"upload_url": "https://example.org"}, [{"owner_id": -1, "id": 2}],
                           {"post_id": 7}]
        app.send(1, "test", ("png", b"sample"), False)
        self.assertIn(b"sample", request.call_args.args[0].data)
        self.assertEqual(api.call_args.kwargs["attachments"], "photo-1_2")

    def test_bad_line_number(self):
        with self.assertRaisesRegex(ValueError, "строка 3"):
            app.parse_groups("club1\n# комментарий\nhttps://example.org")

    @patch.dict("os.environ", {"VK_TOKEN": "dummy"})
    @patch("vk_post.request", side_effect=AssertionError)
    def test_demo_cannot_publish(self, request):
        with self.assertRaises(SystemExit) as result:
            app.main(["groups.example.txt", "--text-file", "post.example.txt", "--publish"])
        self.assertEqual(result.exception.code, 2)
        request.assert_not_called()
