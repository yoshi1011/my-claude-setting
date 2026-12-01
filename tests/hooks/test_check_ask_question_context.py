"""check-ask-question-context.py（AskUserQuestion の前に本文で中身を見せたかを確認するフック）のテスト。

実行: python3 -m unittest discover -s tests -t .
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK_PATH = Path(__file__).resolve().parents[2] / "template" / ".claude" / "hooks" / "check-ask-question-context.py"


def user_text(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def assistant_text(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def assistant_thinking(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": text}]}}


def assistant_tool(tool_id, name, tool_input=None):
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}]},
    }


def tool_result(tool_id, content):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": content}]}}


def ask_input(question, header="H"):
    return {"questions": [{"question": question, "header": header, "multiSelect": False, "options": [{"label": "この案でよい"}, {"label": "変えたい"}]}]}


LONG_PROPOSAL = "LAW-3 の案です。" + "掟ごとに疑いを 0〜100% で持ち、1 日の振り返りで上下させ、70% を超えたら破れる状態にする。" * 3


class RunHookMixin:
    def run_hook(self, records, tool_input, transcript=True):
        """記録ファイルを作ってフックを実行し、(終了コード, 標準エラー) を返す。"""
        with tempfile.TemporaryDirectory() as tmp:
            payload = {"tool_name": "AskUserQuestion", "tool_input": tool_input}
            if transcript:
                path = Path(tmp) / "transcript.jsonl"
                path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
                payload["transcript_path"] = str(path)
            result = subprocess.run(
                [sys.executable, str(HOOK_PATH)],
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
            )
            return result.returncode, result.stderr


class BlockTest(RunHookMixin, unittest.TestCase):
    def test_思考の中だけで案を書いて上の案を指す質問は拒否する(self):
        records = [user_text("掟の仕組みを決めたい"), assistant_thinking(LONG_PROPOSAL)]
        code, stderr = self.run_hook(records, ask_input("LAW-3：疑いの育ち方は上の案でよいですか？"))
        self.assertEqual(code, 2)
        self.assertIn("上の", stderr)
        self.assertIn("本文として書き出して", stderr)

    def test_Documentの更新だけして上記の表を指す質問は拒否する(self):
        records = [
            user_text("進めて"),
            assistant_tool("doc1", "mcp__docs__update", {"payload": LONG_PROPOSAL}),
            tool_result("doc1", "ok"),
        ]
        code, _ = self.run_hook(records, ask_input("上記の表の形で補って良いですか？"))
        self.assertEqual(code, 2)

    def test_一行だけ本文を書いて上に書いた案を指す質問は拒否する(self):
        records = [user_text("見えないので表示して"), assistant_text("LAW-3 の案は、見えるようにここにもう一度書きます。")]
        code, _ = self.run_hook(records, ask_input("LAW-3：上に書いた案でよいですか？"))
        self.assertEqual(code, 2)

    def test_前の回答より前に書いた本文は数えない(self):
        records = [
            user_text("始めて"),
            assistant_text(LONG_PROPOSAL),
            assistant_tool("ask1", "AskUserQuestion", ask_input("LAW-2 はどれにしますか？")),
            tool_result("ask1", 'The user answered: "LAW-2"="両方"'),
        ]
        code, _ = self.run_hook(records, ask_input("LAW-3：上の案でよいですか？"))
        self.assertEqual(code, 2)

    def test_見出しに上記があっても拒否する(self):
        records = [user_text("進めて")]
        code, _ = self.run_hook(records, ask_input("進めて良いですか？", header="上記の確認"))
        self.assertEqual(code, 2)


class AllowTest(RunHookMixin, unittest.TestCase):
    def test_本文に案を書いてから上の案を指す質問は通す(self):
        records = [user_text("掟の仕組みを決めたい"), assistant_thinking("下書き"), assistant_text(LONG_PROPOSAL)]
        code, stderr = self.run_hook(records, ask_input("LAW-3：上の案でよいですか？"))
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")

    def test_ツールの結果のあとに書いた本文も数える(self):
        records = [
            user_text("進めて"),
            assistant_tool("doc1", "mcp__docs__update", {}),
            tool_result("doc1", "ok"),
            assistant_text(LONG_PROPOSAL),
        ]
        code, _ = self.run_hook(records, ask_input("上の表でよいですか？"))
        self.assertEqual(code, 0)

    def test_本文を指さない質問は本文がなくても通す(self):
        records = [user_text("始めて")]
        code, _ = self.run_hook(records, ask_input("INPUT-1：入力のタイミングはどうしますか？"))
        self.assertEqual(code, 0)

    def test_選択肢のこの案でよいは対象にしない(self):
        records = [user_text("始めて")]
        code, _ = self.run_hook(records, ask_input("INPUT-2：経過時間は自動で計算しますか？"))
        self.assertEqual(code, 0)

    def test_画面上のや以上ののように漢字に続く上のは対象にしない(self):
        records = [user_text("始めて")]
        code, _ = self.run_hook(records, ask_input("画面上のコピーできない文字を、3 つ以上の範囲で選べるようにしますか？"))
        self.assertEqual(code, 0)

    def test_記録ファイルの場所がないときは通す(self):
        code, _ = self.run_hook([], ask_input("上の案でよいですか？"), transcript=False)
        self.assertEqual(code, 0)

    def test_記録ファイルが読めないときは通す(self):
        payload = {"tool_name": "AskUserQuestion", "tool_input": ask_input("上の案でよいですか？"), "transcript_path": "/nonexistent/transcript.jsonl"}
        result = subprocess.run([sys.executable, str(HOOK_PATH)], input=json.dumps(payload), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)

    def test_入力がJSONでないときは通す(self):
        result = subprocess.run([sys.executable, str(HOOK_PATH)], input="not json", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)

    def test_スキルの読み込みなどのisMetaの記録はユーザーの入力として扱わない(self):
        records = [
            user_text("始めて"),
            assistant_text(LONG_PROPOSAL),
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": [{"type": "text", "text": "スキルの本文"}]}},
        ]
        code, _ = self.run_hook(records, ask_input("上の案でよいですか？"))
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
