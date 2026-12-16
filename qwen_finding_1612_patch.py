#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qwen_finding_1612_patch.py -- config toggle `tool_parse_mid_sentence_guard` (apply AFTER 1512b).

Symptom (OpenCode): the model wrote `...hoi truoc khi commit:<tool_call><function=question>...`
(tag glued to the sentence); parse_tool_calls skipped the block as a "quoted example" with no
call, no dropped reason and no nudge (looks_like_missed_tool_call is False for <tool_call>), so the
raw XML became the final answer and the real call was lost silently.

The case is ambiguous by nature (real call glued to prose vs. format example quoted mid-sentence),
so the policy moves to config: tool_parse_mid_sentence_guard, default true (unchanged behavior),
false = parse it. Only this guard is switched; every other guard stays unconditional.

Also: tests (existing test_qwen_web2api.py), config.py comment, AGENTS.md, CHANGELOG.md.

Usage (repo root):  --dry-run | (apply) | --revert [--dry-run] | --root DIR.
All edits are checked first and written only if EVERY anchor matches; CRLF/LF kept; idempotent.
"""
import argparse
import os
import sys

EDITS = [
    ('qwen_web2api/tools.py', 'helper: _mid_sentence_guard_enabled',
     r'''def parse_tool_calls(text, allowed_names=None, tool_schemas=None, param_types=None):''',
     r'''def _mid_sentence_guard_enabled():
    """Config `tool_parse_mid_sentence_guard` (default True). Accepts a JSON bool; a string such as
    "false"/"0"/"off"/"no" also means OFF so a quoted value in config.json cannot silently keep the
    guard on."""
    v = CONFIG.get("tool_parse_mid_sentence_guard", True)
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "0", "off", "no", "")
    return bool(v)


def parse_tool_calls(text, allowed_names=None, tool_schemas=None, param_types=None):'''),
    ('qwen_web2api/tools.py', 'guard condition honors the toggle',
     r'''            if prefix:
                continue  # quoted mid-sentence: explanation, not a call''',
     r'''            # Ambiguous by nature (a real call glued to prose vs. a format example quoted mid-sentence):
            # policy is config `tool_parse_mid_sentence_guard`; true = skip silently (default), false =
            # parse it. Every other guard (undeclared tool, broken JSON, unusable arguments) is
            # unconditional.
            if prefix and _mid_sentence_guard_enabled():
                continue  # quoted mid-sentence: explanation, not a call'''),
    ('qwen_web2api/config.py', 'config key tool_parse_mid_sentence_guard',
     r'''    "tool_retry_attempts": 1,
''',
     r'''    "tool_retry_attempts": 1,
    # A tool-call block that starts on a line AFTER other prose ("...commit:<tool_call>...",
    # "Use this: ```tool_call ...") is ambiguous: a real call glued to the sentence by a model that
    # forgot the newline, or a format example quoted mid-sentence. true (default) = treat it as a
    # quoted example and skip it SILENTLY (no call, no nudge; the raw text reaches the client).
    # false = parse it as a call. Use false for ordinary projects where the model never quotes the
    # format (a skipped real call is lost silently); keep true when working on this proxy's own source
    # (false turns a complete, valid quoted example into a phantom tool call that really runs).
    # Only this guard is affected: undeclared tools, broken JSON and unusable arguments stay dropped.
    "tool_parse_mid_sentence_guard": True,
'''),
    ('test_qwen_web2api.py', 'tests: guard toggle (parse level)',
     r'''    def test_mid_sentence_fence_is_not_a_call(self):
        text = ('Use this: ```tool_call\n{"name": "f", "arguments": {}}'
                '\n``` done')
        clean, calls, dropped = tools.parse_tool_calls(text, {"f"}, None)
        self.assertEqual(calls, [])
        self.assertEqual(dropped, [])
        self.assertEqual(clean, text.strip())''',
     r'''    def test_mid_sentence_fence_is_not_a_call(self):
        text = ('Use this: ```tool_call\n{"name": "f", "arguments": {}}'
                '\n``` done')
        clean, calls, dropped = tools.parse_tool_calls(text, {"f"}, None)
        self.assertEqual(calls, [])
        self.assertEqual(dropped, [])
        self.assertEqual(clean, text.strip())

    # ---- finding 1612: config `tool_parse_mid_sentence_guard` ----
    GLUED = ('Test xong roi - hoi truoc khi commit:<tool_call>\n<function=question>\n'
             '<parameter=questions>\n[{"question": "Commit?"}]\n</parameter>\n</function>\n'
             '</tool_call>')

    def _parse_glued(self, text=None, **cfg):
        with mock.patch.dict(CONFIG, cfg):
            return tools.parse_tool_calls(text or self.GLUED, {"question"},
                                          {"question": {"questions"}},
                                          {"question": set()})   # no string-typed params

    def test_mid_sentence_guard_default_is_on_and_skips_silently(self):
        for cfg in ({}, {"tool_parse_mid_sentence_guard": True}):
            clean, calls, dropped = self._parse_glued(**cfg)
            self.assertEqual((calls, dropped), ([], []))      # no call, no reason -> no nudge
            self.assertIn("<tool_call>", clean)              # raw XML reaches the client
        self.assertIs(CONFIG.get("tool_parse_mid_sentence_guard", True), True)

    def test_mid_sentence_guard_off_parses_the_glued_xml_call(self):
        clean, calls, dropped = self._parse_glued(tool_parse_mid_sentence_guard=False)
        self.assertEqual(dropped, [])
        self.assertEqual([c["function"]["name"] for c in calls], ["question"])
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]),
                         {"questions": [{"question": "Commit?"}]})
        self.assertEqual(clean, "Test xong roi - hoi truoc khi commit:")

    def test_mid_sentence_guard_off_parses_the_glued_fence_call(self):
        text = 'Use this: ```tool_call\n{"name": "f", "arguments": {}}\n``` done'
        with mock.patch.dict(CONFIG, {"tool_parse_mid_sentence_guard": False}):
            clean, calls, dropped = tools.parse_tool_calls(text, {"f"}, None)
        self.assertEqual([c["function"]["name"] for c in calls], ["f"])
        self.assertEqual(dropped, [])
        self.assertIn("Use this:", clean)
        self.assertNotIn("tool_call", clean)

    def test_mid_sentence_guard_off_keeps_every_other_guard(self):
        off = {"tool_parse_mid_sentence_guard": False}
        undeclared = 'x: ```tool_call\n{"name": "other", "arguments": {}}\n```'
        with mock.patch.dict(CONFIG, off):
            _c, calls, dropped = tools.parse_tool_calls(undeclared, {"f"}, None)
        self.assertEqual(calls, [])
        self.assertEqual(dropped, ["undeclared tool 'other'"])
        # blocks on their own line parse identically in both modes
        own = self.GLUED.replace("commit:<tool_call>", "commit:\n<tool_call>")
        on_result = self._parse_glued(own)
        off_result = self._parse_glued(own, **off)
        self.assertEqual([c["function"]["arguments"] for c in on_result[1]],
                         [c["function"]["arguments"] for c in off_result[1]])
        self.assertEqual(len(off_result[1]), 1)

    def test_mid_sentence_guard_string_values_follow_their_meaning(self):
        for v in ("false", "False", "0", "off", "no", ""):
            self.assertEqual(len(self._parse_glued(tool_parse_mid_sentence_guard=v)[1]), 1, v)
        for v in ("true", "1", "on", True):
            self.assertEqual(self._parse_glued(tool_parse_mid_sentence_guard=v)[1], [], v)'''),
    ('test_qwen_web2api.py', 'tests: guard toggle (run_turn level)',
     r'''    def test_nested_tool_call_inside_direct_value_returns_only_write(self):''',
     r'''    GLUED_SHELL = ("Chay lenh:<tool_call><function=shell><parameter=command>ls</parameter>"
                   "</function></tool_call>")

    def test_glued_call_guard_on_returns_the_text_without_any_recovery(self):
        """The reported failure: tag glued to prose -> raw XML as the final answer, no call and
        no nudge (dropped=[] and looks_like_missed_tool_call is False for <tool_call>)."""
        seen, (text, _r, calls, _u) = self._turn([self.GLUED_SHELL])
        self.assertEqual(len(seen), 1)
        self.assertEqual(calls, [])
        self.assertIn("<tool_call>", text)

    def test_glued_call_guard_off_reaches_the_client_as_a_native_call(self):
        with mock.patch.dict(CONFIG, {"tool_parse_mid_sentence_guard": False}):
            seen, (text, _r, calls, _u) = self._turn([self.GLUED_SHELL])
        self.assertEqual(len(seen), 1)
        self.assertEqual([c["function"]["name"] for c in calls], ["shell"])
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"command": "ls"})
        self.assertEqual(text.strip(), "Chay lenh:")

    def test_nested_tool_call_inside_direct_value_returns_only_write(self):'''),
    ('AGENTS.md', 'docs: guard toggle paragraph (AGENTS.md)',
     r'''`looks_like_tool_call` (called with `allowed_names=None`) still detects the format
for diagnostics.
''',
     r'''`looks_like_tool_call` (called with `allowed_names=None`) still detects the format
for diagnostics.

Mid-sentence guard (`tool_parse_mid_sentence_guard`, default **true**): a fence / XML block that
starts on a line AFTER other prose (`...commit:<tool_call>...`, `Use this: ```tool_call`) is
ambiguous (a real call glued to the sentence vs. a format example quoted mid-sentence), so the
policy is the user's, not a threshold in the parser. `true` = skip it SILENTLY (no call, no
`dropped` reason, and `looks_like_missed_tool_call` is False for `<tool_call>`, so no nudge either:
the raw XML becomes the answer - the `question` failure of 16/12). `false` = parse it as a call.
Use `false` for ordinary projects (the model never quotes the format; a skipped real call is lost
silently); keep `true` when working on this proxy's own source (`false` makes a complete, valid
quoted example a phantom call that really runs). Only this one guard is switched: undeclared tool,
broken JSON and unusable arguments stay dropped, and blocks that start their own line parse the
same in both modes. A string value (`"false"`, `"0"`, `"off"`, `"no"`) counts as off. Ambiguity
-> toggle; real bugs -> still fixed in the parser.
'''),
    ('AGENTS.md', 'docs: key configuration line (AGENTS.md)',
     r'''  `tool_retry_attempts` (1), `bridge_allow_unverified_worker`''',
     r'''  `tool_retry_attempts` (1), `tool_parse_mid_sentence_guard` (**true**: prose before a block on the
  same line = quoted example, skipped silently; `false` parses it, see "Tool protocol"),
  `bridge_allow_unverified_worker`'''),
    ('CHANGELOG.md', 'docs: finding 1612 entry (CHANGELOG.md)',
     r'''replay with non-placeholder content yet).''',
     r'''replay with non-placeholder content yet).

## finding 1612: `tool_parse_mid_sentence_guard` config toggle (16/12/2026)

Report (OpenCode): the model ended a turn with `...hoi truoc khi commit:<tool_call><function=question>
...` (tag glued to the sentence instead of starting its own line) and the client received the raw XML as
the answer. Reproduced with `parse_tool_calls`: same-line -> `calls=[]`, `dropped=[]`, tag left in the
text; the same text with a newline before the tag -> 1 `question` call. `server._run_turn` has no
recovery because `dropped` is empty and `looks_like_missed_tool_call` returns False for `<tool_call>`.

- **Cause.** `parse_tool_calls` skips a non-JSON block when prose precedes it on the same line (guard
  against format examples quoted mid-sentence). The two readings (real call glued to prose vs. quoted
  example) cannot be told apart from the text alone, and the right default depends on the project.
- **Fix.** New config `tool_parse_mid_sentence_guard` (default `true` = unchanged behavior, silent skip;
  `false` = parse the block). One condition in `parse_tool_calls`; undeclared tools, broken JSON and
  unusable arguments are still dropped, blocks on their own line parse identically in both modes.
  A string value (`"false"`, `"0"`, `"off"`, `"no"`) counts as off. Set `false` in `config.json` for
  ordinary projects; keep `true` when working on this proxy's own source (a complete, valid quoted
  example would otherwise run as a phantom call).
- **Tests.** 7 new cases in `test_qwen_web2api.py` (5 in `TestToolsParsing`, 2 end to end through
  `_run_turn`). Totals after this entry: Python 1193 OK (was 1186), Node 415 pass (unchanged), `node --check extension/bridge.js` OK.
- **Not done.** A "skip + nudge" mode (report the skipped block as a dropped reason so the existing
  retry asks the model to put the call on its own line) would give recovery without turning the guard
  off, at the cost of a wasted retry when a model really quotes the format. Left out: the request was a
  plain toggle.'''),

]


def _eol(text):
    return "\r\n" if "\r\n" in text else "\n"


def run(root, revert, dry):
    texts, eols, problems, log = {}, {}, [], []
    order = list(reversed(EDITS)) if revert else list(EDITS)
    for rel, name, old, new in order:
        path = os.path.join(root, rel)
        if rel not in texts:
            if not os.path.isfile(path):
                problems.append("%s: file not found (%s)" % (name, path))
                continue
            with open(path, "rb") as fh:
                texts[rel] = fh.read().decode("utf-8")
            eols[rel] = _eol(texts[rel])
        eol = eols[rel]
        o, n = old.replace("\n", eol), new.replace("\n", eol)
        t = texts[rel]
        if not revert:
            contains = o in n
            if t.count(n) >= 1 and (contains or t.count(o) == 0):
                log.append("  = already applied : %s [%s]" % (name, rel))
            elif t.count(o) == 1:
                texts[rel] = t.replace(o, n)
                log.append("  + apply           : %s [%s]" % (name, rel))
            else:
                problems.append("%s [%s]: anchor found %d times (expected 1) -- the source "
                                "differs from the one this patch was built on"
                                % (name, rel, t.count(o)))
        else:
            if t.count(n) == 1:
                texts[rel] = t.replace(n, o)
                log.append("  - revert          : %s [%s]" % (name, rel))
            elif t.count(n) == 0 and t.count(o) >= 1:
                log.append("  = already reverted: %s [%s]" % (name, rel))
            else:
                problems.append("%s [%s]: patched text found %d times (expected 1) -- changed by "
                                "a later edit? revert that one first" % (name, rel, t.count(n)))
    print("\n".join(log))
    if problems:
        print("\nNOTHING WRITTEN. Problems:")
        for p in problems:
            print("  ! " + p)
        return 2
    if dry:
        print("\ndry-run: all anchors OK, nothing written.")
        return 0
    for rel, text in texts.items():
        with open(os.path.join(root, rel), "wb") as fh:
            fh.write(text.encode("utf-8"))
    print("\n%s: %d file(s) written." % ("reverted" if revert else "applied", len(texts)))
    if not revert:
        print("Verify:\n  python -m unittest discover -q\n"
              "  node --test test_bridge.js test_images.js test_documents.js test_ux.js "
              "test_launch_token.js test_system_message.js\n  node --check extension/bridge.js")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--dry-run", action="store_true", help="check anchors only, write nothing")
    ap.add_argument("--revert", action="store_true", help="undo this patch")
    a = ap.parse_args()
    sys.exit(run(a.root, a.revert, a.dry_run))


if __name__ == "__main__":
    main()
