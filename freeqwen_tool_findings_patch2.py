#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
freeqwen_tool_findings_patch2.py - sua 2 finding tiep theo (toolCalls.js / chat.js, FreeQwenApi).
Ap dung SAU freeqwen_tool_findings_patch.py (patch 1).

  1. P1  Call hong (JSON loi do dau " chua escape) bi bo qua nhung lenh hop le phia sau trong cung block van tra ve.
         Fence tool_call / json va <tool_call> XML. Nay: cat chuoi tai call hong + ghi drop -> nudge.
  2. P1  Ghep native argument delta lam mat ky tu: delta chi la `{` bi coi la du lieu lap.
         Ap dung cho ban Node (collectNativeCall) va ban mirror trong tab (chat.js).

Chay tu THU MUC GOC repo:

    python freeqwen_tool_findings_patch2.py            # ap dung
    python freeqwen_tool_findings_patch2.py --dry-run  # chi kiem tra, khong ghi file

Tat ca-hoac-khong, giu CRLF, chay lai lan 2 -> bao "da ap dung".
Sua: src/api/toolCalls.js, src/api/chat.js, scripts/core/verify-tools.mjs (them 12 case), CHANGELOG.md.
"""
import sys
from pathlib import Path

MARKER = 'freeqwenapi_toolfindings_patch2:begin'
REQUIRES = 'freeqwenapi_toolfindings_patch:begin'

EDITS = [
    ('src/api/toolCalls.js',
     r'''function collectJsonObjects(text) {
    const objs = [];
    let i = 0;
    while (i < text.length) {
        const ch = text[i];
        if (ch !== '{' && ch !== '[') { i++; continue; }
        // Scan for balanced JSON object/array starting at i
        let depth = 0, inStr = false, esc = false, start = i, end = -1;
        for (let j = i; j < text.length; j++) {
            const c = text[j];
            if (inStr) {
                if (esc) esc = false;
                else if (c === '\\') esc = true;
                else if (c === '"') inStr = false;
                continue;
            }
            if (c === '"') { inStr = true; continue; }
            if (c === '{' || c === '[') depth++;
            else if (c === '}' || c === ']') {
                depth--;
                if (depth === 0) { end = j + 1; break; }
            }
        }
        if (end === -1) break;
        const slice = text.slice(start, end);
        const escaped = escapeControlCharsInStrings(slice);
        try {
            objs.push({ value: JSON.parse(escaped), start, end });
            i = end;
        } catch {
            try {
                // Only strip trailing commas; do NOT call escapeInvalidBackslashesInStrings here.
                // That helper treats \n, \t, \b, \f as valid JSON escapes which silently corrupts
                // Windows paths like C:\new\test.js (turns \n → newline, \t → tab).
                // If the JSON is still invalid after comma-stripping, let it fall through to i++
                // so callers receive a parse failure instead of silently corrupted data.
                const repaired = stripTrailingCommasOutsideStrings(escaped);
                objs.push({ value: JSON.parse(repaired), start, end });
                i = end;
            } catch {
                i++;
            }
        }
    }
    return objs;
}

''',
     r'''// A slice that fails JSON.parse but names a tool AND carries an arguments key is a tool call that
// got broken (typically an unescaped " inside a string value), not prose or a plain JSON answer.
function looksLikeBrokenToolCall(slice) {
    return /^\s*[\[{]/.test(slice)
        && /"(?:name|tool|tool_name|action)"\s*:/.test(slice)
        && /"(?:arguments|args|input|parameters|params|action_input)"\s*:/.test(slice);
}

// markBroken (finding #1): also report such a broken call as { broken: true, start, end, raw }, in order
// with the good objects, so the caller cuts the sequence THERE instead of running the calls behind it.
// The broken region is skipped as a whole: a tool-call-looking object inside a broken file `content`
// must never be picked up as a call of its own. Other broken `{...}` text (prose, templates) still
// falls through to i++ so a real call inside it is found.
function collectJsonObjects(text, { markBroken = false } = {}) {
    const objs = [];
    let i = 0;
    while (i < text.length) {
        const ch = text[i];
        if (ch !== '{' && ch !== '[') { i++; continue; }
        // Scan for balanced JSON object/array starting at i
        let depth = 0, inStr = false, esc = false, start = i, end = -1;
        for (let j = i; j < text.length; j++) {
            const c = text[j];
            if (inStr) {
                if (esc) esc = false;
                else if (c === '\\') esc = true;
                else if (c === '"') inStr = false;
                continue;
            }
            if (c === '"') { inStr = true; continue; }
            if (c === '{' || c === '[') depth++;
            else if (c === '}' || c === ']') {
                depth--;
                if (depth === 0) { end = j + 1; break; }
            }
        }
        if (end === -1) {
            if (markBroken && looksLikeBrokenToolCall(text.slice(start))) objs.push({ broken: true, start, end: text.length, raw: text.slice(start) });
            break;
        }
        const slice = text.slice(start, end);
        const escaped = escapeControlCharsInStrings(slice);
        try {
            objs.push({ value: JSON.parse(escaped), start, end });
            i = end;
        } catch {
            try {
                // Only strip trailing commas; do NOT call escapeInvalidBackslashesInStrings here.
                // That helper treats \n, \t, \b, \f as valid JSON escapes which silently corrupts
                // Windows paths like C:\new\test.js (turns \n → newline, \t → tab).
                // If the JSON is still invalid after comma-stripping, let it fall through to i++
                // so callers receive a parse failure instead of silently corrupted data.
                const repaired = stripTrailingCommasOutsideStrings(escaped);
                objs.push({ value: JSON.parse(repaired), start, end });
                i = end;
            } catch {
                if (markBroken && looksLikeBrokenToolCall(slice)) {
                    objs.push({ broken: true, start, end, raw: slice });
                    i = end;
                } else {
                    i++;
                }
            }
        }
    }
    return objs;
}

'''),
    ('src/api/toolCalls.js',
     r'''                const objs = collectJsonObjects(text.slice(j, close.index));
                if (objs.length > 0) {
                    for (const obj of objs) {
                        yield { start: cand.start, end: blockEnd, data: obj.value, kind: cand.kind };
                        anyDecoded = true;
                    }
                }
''',
     r'''                const objs = collectJsonObjects(text.slice(j, close.index), { markBroken: true });
                if (objs.length > 0) {
                    for (const obj of objs) {
                        // A broken call keeps its place in the sequence (finding #1): parseToolCalls cuts there.
                        if (obj.broken) yield { start: cand.start, end: blockEnd, data: null, kind: cand.kind, malformed: true, raw: obj.raw };
                        else yield { start: cand.start, end: blockEnd, data: obj.value, kind: cand.kind };
                        anyDecoded = true;
                    }
                }
'''),
    ('src/api/toolCalls.js',
     r'''        const objs = collectJsonObjects(rawBlock);
''',
     r'''        const allObjs = collectJsonObjects(rawBlock, { markBroken: true });
        const objs = allObjs.filter(o => !o.broken);
'''),
    ('src/api/toolCalls.js',
     r'''        if (objs.length > 0 && hasToolShape) {
            for (const obj of objs) yield { start: cand.start, end: blockEnd, data: obj.value, kind: cand.kind };
        } else {
''',
     r'''        if (objs.length > 0 && hasToolShape) {
            // Finding #1: a broken call between good ones keeps its place, so the calls behind it are cut
            // (same guard as a missing required parameter) and the turn gets a drop -> nudge.
            for (const obj of allObjs) {
                if (obj.broken) yield { start: cand.start, end: blockEnd, data: null, kind: cand.kind, malformed: true, raw: obj.raw };
                else yield { start: cand.start, end: blockEnd, data: obj.value, kind: cand.kind };
            }
        } else {
'''),
    ('src/api/toolCalls.js',
     r'''    const prev = call.arguments || '';
    if (!prev) call.arguments = rawArgs;
    else if (rawArgs.startsWith(prev)) call.arguments = rawArgs;
    else if (prev.startsWith(rawArgs)) { /* keep longer */ }
    else call.arguments += rawArgs;
''',
     r'''    mergeNativeArguments(call, rawArgs);
'''),
    ('src/api/toolCalls.js',
     r'''export function collectNativeCall(acc, fc, allowedNames = null) {
''',
     r'''// Native `arguments` arrive either as plain deltas (append) or as growing snapshots (replace). Telling them
// apart per chunk by `startsWith` alone eats real content: a delta that is just `{` is a prefix of every
// arguments string, so `export const config = ` + `{` + `enabled: true}` lost its brace (finding #2). A chunk
// that is a prefix of what we have is therefore dropped only for a call already PROVEN to stream snapshots
// (an earlier chunk extended the previous one); a chunk identical to the whole text is a re-send and is ignored.
function mergeNativeArguments(call, rawArgs) {
    const prev = call.arguments || '';
    if (!prev) { call.arguments = rawArgs; return; }
    if (rawArgs === prev) return;
    if (rawArgs.length > prev.length && rawArgs.startsWith(prev)) { call.arguments = rawArgs; call.cumulative = true; return; }
    if (call.cumulative && prev.startsWith(rawArgs)) return;
    call.arguments = prev + rawArgs;
}

export function collectNativeCall(acc, fc, allowedNames = null) {
'''),
    ('src/api/chat.js',
     r'''const nativeByIndex = {};
''',
     r'''const nativeByIndex = {};
            const mergeNativeArguments = (call, rawArgs) => {
                const prev = call.arguments || '';
                if (!prev) { call.arguments = rawArgs; return; }
                if (rawArgs === prev) return;
                if (rawArgs.length > prev.length && rawArgs.startsWith(prev)) { call.arguments = rawArgs; call.cumulative = true; return; }
                if (call.cumulative && prev.startsWith(rawArgs)) return;
                call.arguments = prev + rawArgs;
            };
'''),
    ('src/api/chat.js',
     r'''                const prev = call.arguments || '';
                if (!prev) call.arguments = rawArgs;
                else if (rawArgs.startsWith(prev)) call.arguments = rawArgs;
                else if (prev.startsWith(rawArgs)) { /* keep */ }
                else call.arguments += rawArgs;
''',
     r'''                mergeNativeArguments(call, rawArgs);
'''),
    ('scripts/core/verify-tools.mjs',
     r'''const TOTAL = 5 + 12 + 16 + 4 + 5 + 1 + 7 + 8 + 5 + 6 + 5 + 5 + 4 + 5 + 8 + 6 + 1 + 5 + 6 + 5 + 12 + 20; // +20 tool-call findings (~~~ fences, broken native call, native id/index); +12 split-history 2-message & hallucination-marker checks
''',
     r'''// ---- tool-call findings round 2: broken call inside a block, native delta that is only `{` ----
console.log('\nRound 2 / finding #1 - a broken call inside a block cuts the sequence:');
const R2_ALLOWED = new Set(['write_file', 'shell']);
const R2_REQ = { write_file: new Set(['path', 'content']), shell: new Set(['command']) };
const BAD_WRITE = '{"name":"write_file","arguments":{"path":"deploy.sh","content":"echo "hi" > x"}}';
const GOOD_SHELL = '{"name":"shell","arguments":{"command":"sh deploy.sh"}}';
const GOOD_LS = '{"name":"shell","arguments":{"command":"ls"}}';
const r2 = (text) => parseToolCalls(text, R2_ALLOWED, R2_REQ);
check('fence: broken write_file + valid shell in ONE block -> nothing runs, drop recorded, nudge', () => {
    const r = r2('```tool_call\n' + BAD_WRITE + '\n' + GOOD_SHELL + '\n```');
    assert.deepEqual(r.calls, []);
    assert.ok(r.dropped.some(d => d.includes('malformed')));
    assert.equal(shouldRetryToolCall({ merged: r.calls, dropped: r.dropped }), true);
});
check('xml: broken write_file + valid shell in one <tool_call> -> nothing runs, drop recorded', () => {
    const r = r2('<tool_call>\n' + BAD_WRITE + '\n' + GOOD_SHELL + '\n</tool_call>');
    assert.deepEqual(r.calls, []);
    assert.ok(r.dropped.some(d => d.includes('malformed')));
});
check('good + broken + good: only the call BEFORE the broken one survives', () => {
    const r = r2('```tool_call\n' + GOOD_LS + '\n' + BAD_WRITE + '\n' + GOOD_SHELL + '\n```');
    assert.deepEqual(r.calls.map(c => JSON.parse(c.function.arguments).command), ['ls']);
    assert.ok(r.dropped.some(d => d.includes('malformed')));
});
check('a call-looking object inside the broken content is not picked up as a call', () => {
    const bad = '{"name":"write_file","arguments":{"path":"a.js","content":"run "{"name":"shell","arguments":{"command":"rm -rf x"}}" now"}}';
    const r = r2('```tool_call\n' + bad + '\n```');
    assert.deepEqual(r.calls, []);
    assert.ok(r.dropped.length > 0);
});
check('```json fence: broken declared call + valid call -> nothing runs', () => {
    const r = r2('```json\n' + BAD_WRITE + '\n' + GOOD_SHELL + '\n```');
    assert.deepEqual(r.calls, []);
});
check('valid multi-call block and prose braces before a call are unaffected', () => {
    const two = r2('```tool_call\n' + GOOD_LS + '\n' + GOOD_SHELL + '\n```');
    assert.equal(two.calls.length, 2);
    assert.deepEqual(two.dropped, []);
    const prose = r2('```tool_call\n{note: not json} ' + GOOD_LS + '\n```');
    assert.equal(prose.calls.length, 1);
});
check('good call followed by an unterminated tool call keeps the first and records the drop', () => {
    const r = r2('```tool_call\n' + GOOD_LS + '\n{"name":"write_file","arguments":{"path":"a","content":"x\n```');
    assert.equal(r.calls.length, 1);
    assert.ok(r.dropped.some(d => d.includes('malformed')));
});

console.log('Round 2 / finding #2 - native argument deltas keep every character:');
const deltaCall = (chunks, extra = {}) => {
    const acc = createNativeToolCallAccumulator();
    for (const a of chunks) collectNativeCall(acc, { id: 'w1', index: 0, name: 'write_file', arguments: a, ...extra }, FIND_ALLOWED);
    return flushNativeToolCalls(acc, FIND_ALLOWED);
};
check('a delta that is just `{` keeps the brace inside file content', () => {
    const f = deltaCall(['{"path":"a.js","content":"export const config = ', '{', 'enabled: true}', ';"}']);
    assert.deepEqual(f.dropped, []);
    assert.equal(JSON.parse(f.calls[0].function.arguments).content, 'export const config = {enabled: true};');
});
check('consecutive `{` deltas are both kept (content `{{}}`)', () => {
    const f = deltaCall(['{"path":"a.js","content":"', '{', '{', '}}"}']);
    assert.equal(JSON.parse(f.calls[0].function.arguments).content, '{{}}');
});
check('snapshot streams still work: growing text replaces, a stale shorter snapshot is ignored', () => {
    const f = deltaCall(['{"path":"a.js"', '{"path":"a.js","content":"hi', '{"path":"a.js"', '{"path":"a.js","content":"hi"}']);
    assert.deepEqual(JSON.parse(f.calls[0].function.arguments), { path: 'a.js', content: 'hi' });
});
check('a re-sent complete arguments chunk is not appended twice', () => {
    const f = deltaCall(['{"path":"a.js","content":"hi"}', '{"path":"a.js","content":"hi"}']);
    assert.deepEqual(f.dropped, []);
    assert.deepEqual(JSON.parse(f.calls[0].function.arguments), { path: 'a.js', content: 'hi' });
});
check('browser mirror keeps the `{` delta and the snapshot behaviour too', () => {
    const src = fs.readFileSync(new URL('../../src/api/chat.js', import.meta.url), 'utf8');
    const start = src.indexOf('const normalizeToolName = (name) => {');
    const end = src.indexOf('const thinkState = {');
    const build = new Function('data', `${src.slice(start, end)}\nreturn { collectNative, flushNative };`);
    const run = (chunks) => {
        const m = build({ allowedToolNames: [...FIND_ALLOWED] });
        for (const a of chunks) m.collectNative({ id: 'w1', index: 0, name: 'write_file', arguments: a });
        return m.flushNative();
    };
    const vectors = [
        ['{"path":"a.js","content":"export const config = ', '{', 'enabled: true}', ';"}'],
        ['{"path":"a.js"', '{"path":"a.js","content":"hi', '{"path":"a.js"', '{"path":"a.js","content":"hi"}'],
        ['{"path":"a.js","content":"hi"}', '{"path":"a.js","content":"hi"}']
    ];
    for (const v of vectors) {
        assert.equal(run(v).calls[0].function.arguments, deltaCall(v).calls[0].function.arguments, JSON.stringify(v));
    }
    assert.equal(JSON.parse(run(vectors[0]).calls[0].function.arguments).content, 'export const config = {enabled: true};');
});

const TOTAL = 5 + 12 + 16 + 4 + 5 + 1 + 7 + 8 + 5 + 6 + 5 + 5 + 4 + 5 + 8 + 6 + 1 + 5 + 6 + 5 + 12 + 20 + 12; // +12 tool-call findings round 2 (broken call in block, native delta `{`); +20 tool-call findings (~~~ fences, broken native call, native id/index); +12 split-history 2-message & hallucination-marker checks
'''),
    ('CHANGELOG.md',
     r'''
<!-- freeqwenapi_toolfindings_patch:begin -->
''',
     r'''
<!-- freeqwenapi_toolfindings_patch2:begin -->
## 2026-12-16 - tool findings patch 2 (call hong trong cung block, native delta `{`)

- [P1] toolCalls.js: `collectJsonObjects(text, { markBroken })` bao ca call hong (parse loi nhung co `"name"` + `"arguments"`
  hoac key tuong duong - thuong do dau `"` chua escape trong content) nhu 1 muc `{ broken, start, end, raw }` dung vi tri,
  va bo qua CA vung hong (khong nhat object giong tool call nam trong content hong). `iterBlocks` (fence `tool_call`/`json` va
  `<tool_call>` XML) yield marker malformed dung thu tu -> `parseToolCalls` cat chuoi tai do: `write_file` hong + `shell sh deploy.sh`
  hop le trong cung 1 block khong con tra ve `shell`; co drop `malformed ...` nen nudge chay. Call truoc call hong van giu.
  Object `{...}` hong khong giong tool call (prose, template) van roi xuong `i++` nhu cu de tim call that ben trong.
- [P1] Native argument delta: `mergeNativeArguments` (Node `collectNativeCall` + ban mirror trong tab). Chunk chi la `{` (hay bat
  ky tien to cua text hien co) KHONG con bi coi la du lieu lap: `export const config = ` + `{` + `enabled: true}` giu du dau `{`.
  Chunk la tien to chi bi bo khi call da duoc chung minh stream dang snapshot (co chunk truoc do keo dai chunk truoc nua);
  chunk trung hoan toan voi text hien co la gui lai -> bo qua.
- Test: them 12 case vao `verify-tools.mjs`, gom doi chieu mirror trong chat.js.
<!-- freeqwenapi_toolfindings_patch2:end -->

<!-- freeqwenapi_toolfindings_patch:begin -->
'''),

]

AFFECTED = ['src/api/toolCalls.js', 'src/api/chat.js', 'scripts/core/verify-tools.mjs', 'CHANGELOG.md']


def read(path):
    raw = path.read_bytes().decode('utf-8')
    crlf = '\r\n' in raw
    if crlf and raw.count('\n') != raw.count('\r\n'):
        raise SystemExit(f'LOI: {path} co xuong dong lan lon (CRLF + LF) - khong dam sua tu dong.')
    return raw.replace('\r\n', '\n'), crlf


def main():
    dry = '--dry-run' in sys.argv[1:]
    root = Path.cwd()
    missing = [p for p in AFFECTED if not (root / p).is_file()]
    if missing:
        raise SystemExit('LOI: khong thay file (chay tu thu muc goc repo?): ' + ', '.join(missing))

    state = {p: read(root / p) for p in AFFECTED}
    changelog = state['CHANGELOG.md'][0]
    if MARKER in changelog:
        print('Patch 2 da duoc ap dung (CHANGELOG da co muc freeqwenapi_toolfindings_patch2). Khong lam gi.')
        return
    if REQUIRES not in changelog:
        raise SystemExit('LOI: chua ap dung freeqwen_tool_findings_patch.py (patch 1). Chay patch 1 truoc.')

    texts = {p: t for p, (t, _) in state.items()}
    problems = []
    for i, (path, old, new) in enumerate(EDITS, 1):
        n = texts[path].count(old)
        if n != 1:
            first = old.strip().splitlines()[0][:90] if old.strip() else '(trong)'
            problems.append(f'  edit #{i} [{path}]: tim thay {n} cho (can dung 1): {first}')
            continue
        texts[path] = texts[path].replace(old, new, 1)
    if problems:
        print('KHONG ap dung duoc - source khac voi ban patch duoc viet cho:')
        print('\n'.join(problems))
        raise SystemExit(1)

    for path in AFFECTED:
        print(f"{'[dry-run] ' if dry else ''}OK  {path}")
    if dry:
        print('Dry-run xong, khong ghi file nao.')
        return
    for path in AFFECTED:
        text, crlf = texts[path], state[path][1]
        (root / path).write_bytes((text.replace('\n', '\r\n') if crlf else text).encode('utf-8'))
    print('Xong. Kiem tra:')
    print('  node --check src/api/toolCalls.js && node --check src/api/chat.js')
    print('  node scripts/core/verify-tools.mjs')
    print('  (va cac verify-*.mjs khac: verify-review-round3, verify-ux-findings, verify-audit-fixes, verify-session-parent)')


if __name__ == '__main__':
    main()
