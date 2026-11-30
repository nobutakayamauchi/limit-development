import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "repo_intake.py"
spec = importlib.util.spec_from_file_location("repo_intake", SCRIPT)
repo_intake = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(repo_intake)


class RepoIntakeTests(unittest.TestCase):
    def test_selects_only_new_nonignored_repos(self):
        config = {
            "created_after": "2026-08-19T07:29:00Z",
            "ignore": ["me/ignore"],
            "skip_forks": True,
            "skip_archived": True,
        }
        repos = [
            {"full_name": "me/old", "created_at": "2026-08-19T07:00:00Z", "fork": False, "archived": False},
            {"full_name": "me/new", "created_at": "2026-08-19T08:00:00Z", "fork": False, "archived": False},
            {"full_name": "me/ignore", "created_at": "2026-08-19T09:00:00Z", "fork": False, "archived": False},
            {"full_name": "me/fork", "created_at": "2026-08-19T09:00:00Z", "fork": True, "archived": False},
        ]
        selected = repo_intake.select_new_repositories(repos, config)
        self.assertEqual([r["full_name"] for r in selected], ["me/new"])

    def test_issue_body_requires_human_wall_ball(self):
        body = repo_intake.build_issue_body({
            "full_name": "me/new-tool",
            "html_url": "https://github.com/me/new-tool",
            "description": "test",
        })
        self.assertIn("回答が終わるまで公開カード / LPは自動生成しません", body)
        self.assertIn("非エンジニア", body)
        self.assertIn("CAROUSEL", body)
        self.assertIn("CTA", body)

    def test_issue_title_is_stable_for_dedupe(self):
        self.assertEqual(repo_intake.issue_title("me/tool"), "[FGE intake] me/tool")


class RepoIntakeAPITests(unittest.TestCase):
    def setUp(self):
        # All credentials are synthetic; an unconfigured request fails locally.
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.urlopen = self.enterContext(patch.object(
            repo_intake.urllib.request, "urlopen",
            side_effect=AssertionError("Unexpected API request"),
        ))
        self.stdout = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.config = Path(temp) / "intake.json"
        self.config.write_text(json.dumps({
            "owner": "me", "target_repo": "me/site",
            "created_after": "2026-08-19T07:29:00Z",
        }), encoding="utf-8")
        self.repo = {
            "full_name": "me/new", "owner": {"login": "me"},
            "created_at": "2026-08-19T08:00:00Z", "private": False, "visibility": "public",
        }

    @staticmethod
    def response(payload):
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    def run_main(self, *, dry_run=True):
        return repo_intake.main([
            "--config", str(self.config), *(["--dry-run"] if dry_run else []),
        ])

    def requests(self):
        return [call.args[0] for call in self.urlopen.call_args_list]

    def test_github_token_authenticates_public_fetch_when_private_token_missing_or_empty(self):
        for private_env in ({}, {"FGE_REPO_INTAKE_TOKEN": ""}):
            with self.subTest(private_env=private_env), patch.dict(
                os.environ, {"GITHUB_TOKEN": "actions-test-token", **private_env}, clear=True,
            ):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [self.response([self.repo])]
                self.assertEqual(self.run_main(), 0)
                self.assertEqual(self.urlopen.call_count, 1)
                req = self.requests()[0]
                self.assertEqual(urllib.parse.urlsplit(req.full_url).path, "/users/me/repos")
                self.assertEqual(req.get_header("Authorization"), "Bearer actions-test-token")
                self.assertEqual(req.get_method(), "GET")

    def test_public_authentication_is_preserved_across_pages(self):
        os.environ["GITHUB_TOKEN"] = "actions-test-token"
        self.urlopen.side_effect = [
            self.response([self.repo] * 100), self.response([]),
        ]
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.urlopen.call_count, 2)
        for page, req in enumerate(self.requests(), start=1):
            parts = urllib.parse.urlsplit(req.full_url)
            self.assertEqual(parts.path, "/users/me/repos")
            self.assertEqual(urllib.parse.parse_qs(parts.query), {
                "type": ["owner"], "sort": ["created"], "direction": ["desc"],
                "per_page": ["100"], "page": [str(page)],
            })
            self.assertEqual(req.get_header("Authorization"), "Bearer actions-test-token")

    def test_private_token_preserves_private_endpoint_and_owner_filter(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="private-test-token", GITHUB_TOKEN="actions-test-token")
        public_repo = {**self.repo, "owner": {"login": "ME"}}
        private_repo = {**public_repo, "full_name": "me/private-fixture", "private": True, "visibility": "private"}
        other_repo = {**self.repo, "full_name": "other/hidden", "owner": {"login": "other"}}
        self.urlopen.side_effect = [self.response([public_repo, private_repo, other_repo])]
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(json.loads(self.stdout.getvalue()), {"candidates": ["me/new"]})
        self.assertEqual(self.urlopen.call_count, 1)
        req = self.requests()[0]
        parts = urllib.parse.urlsplit(req.full_url)
        self.assertEqual(parts.path, "/user/repos")
        self.assertEqual(urllib.parse.parse_qs(parts.query), {
            "affiliation": ["owner"], "visibility": ["all"], "sort": ["created"],
            "direction": ["desc"], "per_page": ["100"], "page": ["1"],
        })
        self.assertEqual(req.get_header("Authorization"), "Bearer private-test-token")

    def test_no_tokens_preserves_anonymous_public_dry_run(self):
        self.urlopen.side_effect = [self.response([self.repo])]
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(json.loads(self.stdout.getvalue()), {"candidates": ["me/new"]})
        self.assertEqual(self.urlopen.call_count, 1)
        req = self.requests()[0]
        self.assertEqual(urllib.parse.urlsplit(req.full_url).path, "/users/me/repos")
        self.assertIsNone(req.get_header("Authorization"))

    def test_missing_issue_token_never_creates_an_issue(self):
        for tokens in ({}, {"FGE_REPO_INTAKE_TOKEN": "private-test-token"}):
            with self.subTest(tokens=tokens), patch.dict(os.environ, tokens, clear=True):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [self.response([self.repo])]
                self.assertEqual(self.run_main(dry_run=False), 2)
                self.assertEqual(self.urlopen.call_count, 1)
                self.assertEqual(self.requests()[0].get_method(), "GET")
        self.assertIn("GITHUB_TOKEN is required", self.stderr.getvalue())

    def test_issue_operations_keep_github_token_and_existing_review_gate(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="private-test-token", GITHUB_TOKEN="actions-test-token")
        self.urlopen.side_effect = [
            self.response([self.repo]), self.response([]), self.response({"number": 1}),
        ]
        self.assertEqual(self.run_main(dry_run=False), 0)
        requests = self.requests()
        self.assertEqual([req.get_method() for req in requests], ["GET", "GET", "POST"])
        self.assertEqual(requests[0].get_header("Authorization"), "Bearer private-test-token")
        for req in requests[1:]:
            self.assertEqual(req.get_header("Authorization"), "Bearer actions-test-token")
            self.assertEqual(urllib.parse.urlsplit(req.full_url).path, "/repos/me/site/issues")
        body = json.loads(requests[2].data)
        self.assertEqual(body["title"], "[FGE intake] me/new")
        self.assertIn("回答が終わるまで公開カード / LPは自動生成しません", body["body"])
        self.assertIn("公開は従来どおり人間のレビューゲートを通します", body["body"])

    def test_private_candidate_requires_a_private_issue_tracker(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="fixture", GITHUB_TOKEN="actions-fixture")
        candidate = {**self.repo, "private": True, "visibility": "private"}
        for target_private in (False, True):
            with self.subTest(target_private=target_private):
                self.urlopen.reset_mock()
                responses = [[candidate, candidate], {"private": target_private, "visibility": "private" if target_private else "public"}, []]
                if target_private:
                    responses.append({"number": 1})
                self.urlopen.side_effect = [self.response(payload) for payload in responses]
                self.assertEqual(self.run_main(dry_run=False), 0)
                posts = [req for req in self.requests() if req.get_method() == "POST"]
                self.assertEqual(len(posts), int(target_private))
                self.assertNotIn("me/new", self.stdout.getvalue() + self.stderr.getvalue())
                if posts:
                    self.assertEqual(json.loads(posts[0].data)["title"], "[FGE intake] me/new")

    def test_existing_intake_is_not_created_again(self):
        os.environ["GITHUB_TOKEN"] = "actions-test-token"
        self.urlopen.side_effect = [
            self.response([self.repo]), self.response([{"title": "[FGE intake] me/new"}]),
        ]
        self.assertEqual(self.run_main(dry_run=False), 0)
        self.assertEqual([req.get_method() for req in self.requests()], ["GET", "GET"])
        self.assertEqual(json.loads(self.stdout.getvalue())["created_intakes"], [])

    def test_http_failures_stop_before_issue_access_without_anonymous_retry(self):
        cases = [
            (401, "Bad credentials"), (403, "API rate limit exceeded"),
            (403, "Resource not accessible by integration"),
            (429, "You have exceeded a secondary rate limit"), (500, "Internal Server Error"),
        ]
        for private_token in (None, "private-test-token"):
            for code, message in cases:
                with self.subTest(private_token=private_token, code=code, message=message):
                    os.environ.clear()
                    os.environ["GITHUB_TOKEN"] = "actions-test-token"
                    if private_token:
                        os.environ["FGE_REPO_INTAKE_TOKEN"] = private_token
                    self.urlopen.reset_mock()
                    self.urlopen.side_effect = urllib.error.HTTPError(
                        "https://api.github.com/test", code, message, {},
                        self.response({"message": message}),
                    )
                    reason = "rate limit" if "rate limit" in message.lower() else "request failed"
                    with self.assertRaisesRegex(RuntimeError, f"GitHub API {code}: {reason}"):
                        self.run_main(dry_run=False)
                    self.assertEqual(self.urlopen.call_count, 1)
                    req = self.requests()[0]
                    self.assertEqual(req.get_method(), "GET")
                    self.assertEqual(req.get_header("Authorization"), f"Bearer {private_token or 'actions-test-token'}")

    def test_later_page_rate_limit_does_not_process_partial_repositories(self):
        os.environ["GITHUB_TOKEN"] = "actions-test-token"
        self.urlopen.side_effect = [
            self.response([self.repo] * 100),
            urllib.error.HTTPError(
                "https://api.github.com/test", 403, "Forbidden", {},
                self.response({"message": "API rate limit exceeded"}),
            ),
        ]
        with self.assertRaisesRegex(RuntimeError, "GitHub API 403: rate limit"):
            self.run_main(dry_run=False)
        self.assertEqual(self.urlopen.call_count, 2)
        for req in self.requests():
            self.assertEqual(urllib.parse.urlsplit(req.full_url).path, "/users/me/repos")
            self.assertEqual(req.get_method(), "GET")
        self.assertEqual(self.stdout.getvalue(), "")

    def test_uncertain_visibility_and_internal_repositories_stay_out_of_public_output(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="fixture", GITHUB_TOKEN="actions-fixture")
        unknown = {**self.repo, "full_name": "me/hidden", "description": "hidden-description"}
        unknown.pop("private")
        internal = {**unknown, "visibility": "internal", "private": False}
        incomplete = {**unknown, "private": False}
        incomplete.pop("visibility")
        for dry_run in (False, True):
            with self.subTest(dry_run=dry_run):
                self.urlopen.reset_mock()
                responses = [[unknown, internal, incomplete, self.repo]]
                if not dry_run:
                    responses.extend([[], {"number": 1}])
                self.urlopen.side_effect = [self.response(x) for x in responses]
                self.assertEqual(self.run_main(dry_run=dry_run), 0)
                for req in self.requests():
                    if req.get_method() == "POST":
                        self.assertEqual(json.loads(req.data)["title"], "[FGE intake] me/new")
                        self.assertNotIn(b"hidden", req.data)
                self.assertNotIn("hidden", self.stdout.getvalue() + self.stderr.getvalue())

    def test_unconfirmed_issue_tracker_never_gets_a_private_issue(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="fixture", GITHUB_TOKEN="actions-fixture")
        hidden = {**self.repo, "private": True, "visibility": "private"}
        for target in ({}, {"private": True}, {"private": True, "visibility": "internal"}):
            with self.subTest(target=target):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [self.response(item) for item in ([hidden], target, [])]
                self.assertEqual(self.run_main(dry_run=False), 0)
                self.assertEqual([r.get_method() for r in self.requests()], ["GET"] * 3)

    def test_closed_intake_on_next_page_and_pr_title(self):
        os.environ["GITHUB_TOKEN"] = "fixture"
        new = {**self.repo, "full_name": "me/next"}
        pr = {"title": "[FGE intake] me/next", "pull_request": {}}
        closed = {"title": "[FGE intake] me/new", "state": "closed"}
        self.urlopen.side_effect = [self.response(x) for x in (
            [self.repo, new, new], [pr] * 100, [closed], {"number": 9},
        )]
        self.assertEqual(self.run_main(dry_run=False), 0)
        reqs = self.requests()
        self.assertIn("state=all", reqs[1].full_url)
        self.assertIn("page=2", reqs[2].full_url)
        self.assertEqual([json.loads(r.data)["title"] for r in reqs if r.data], ["[FGE intake] me/next"])

    def test_failed_visibility_lookup_stops_before_any_post(self):
        os.environ.update(FGE_REPO_INTAKE_TOKEN="fixture", GITHUB_TOKEN="actions-fixture")
        private = {**self.repo, "full_name": "me/hidden", "private": True, "visibility": "private"}
        error = urllib.error.HTTPError("https://api.github.com/test", 403, "Forbidden", {}, self.response({}))
        self.urlopen.side_effect = [self.response([self.repo, private]), error]
        with self.assertRaisesRegex(RuntimeError, "GitHub API 403"):
            self.run_main(dry_run=False)
        self.assertEqual([r.get_method() for r in self.requests()], ["GET", "GET"])
        self.assertEqual(self.stdout.getvalue(), "")

    def test_retry_after_interrupted_post_rechecks_issue_titles(self):
        os.environ["GITHUB_TOKEN"] = "fixture"
        lost = urllib.error.URLError("connection interrupted")
        self.urlopen.side_effect = [self.response([self.repo]), self.response([]), lost]
        with self.assertRaises(urllib.error.URLError):
            self.run_main(dry_run=False)
        self.assertEqual([r.get_method() for r in self.requests()], ["GET", "GET", "POST"])
        self.urlopen.reset_mock()
        self.urlopen.side_effect = [
            self.response([self.repo]), self.response([{"title": "[FGE intake] me/new"}]),
        ]
        self.assertEqual(self.run_main(dry_run=False), 0)
        self.assertEqual([r.get_method() for r in self.requests()], ["GET", "GET"])

    def test_http_error_keeps_rate_hints_and_redacts_server_content(self):
        import traceback
        error = urllib.error.HTTPError(
            "https://api.github.com/test", 403, "hidden-reason",
            {"X-RateLimit-Remaining": "0", "Retry-After": "60", "X-RateLimit-Reset": "hidden-header"},
            self.response({"message": "hidden-name", "errors": ["hidden-description"]}),
        )
        self.urlopen.side_effect = error
        try:
            self.run_main()
        except RuntimeError:
            trace = traceback.format_exc()
        else:
            self.fail("Expected an API error")
        self.assertIn("GitHub API 403: rate limit", trace)
        self.assertIn("Retry-After=60", trace)
        self.assertIn("X-RateLimit-Remaining=0", trace)
        self.assertNotIn("hidden", trace)

    def test_network_or_invalid_json_failure_does_not_access_issues(self):
        os.environ["GITHUB_TOKEN"] = "actions-test-token"
        for failure, exception in (
            (urllib.error.URLError("connection unavailable"), urllib.error.URLError),
            (io.BytesIO(b"not JSON"), json.JSONDecodeError),
        ):
            with self.subTest(exception=exception):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [failure]
                with self.assertRaises(exception):
                    self.run_main(dry_run=False)
                self.assertEqual(self.urlopen.call_count, 1)
                self.assertEqual(self.requests()[0].get_method(), "GET")


if __name__ == "__main__":
    unittest.main()
