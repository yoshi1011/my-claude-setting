#!/usr/bin/env python3
"""AskUserQuestion の質問が「上の案」「上記の表」など本文を指しているのに、本文に中身が書かれていなければ拒否する。

思考（thinking）の中だけで案を書いて質問すると、ユーザーには案が見えないため。
PreToolUse フック（matcher: AskUserQuestion）として使う。
判定できないとき（記録ファイルが読めないなど）は通す。
"""

import json
import re
import sys

# 本文を指す言い回し。「画面上の」「以上の」のように漢字に続く「上の」は対象外にする
REFERENCE_PATTERN = re.compile(
    r"(?<![一-鿿])上の"
    r"|上記"
    r"|上に(書|示|挙|まとめ|載)"
    r"|上で(書|示|挙|まとめ)"
    r"|(?<![一-鿿])下の(案|表|一覧|内容)"
    r"|以下の(案|表|一覧|内容)"
    r"|本文の(案|表|一覧|内容)"
    r"|この(表|一覧)"
)

# 質問より前に、この文字数以上の本文が出ていれば中身を見せたとみなす
MIN_VISIBLE_TEXT_LENGTH = 100

BLOCK_MESSAGE = (
    "質問文が「{phrase}」のように本文の案・表を指していますが、ユーザーが最後に入力してから、"
    "本文として出力した文章が {length} 文字しかありません。"
    "思考（thinking）の中で下書きした案や、Document・ファイルにだけ書いた内容は、ユーザーの画面には表示されません。"
    "判断してほしい案・表・一覧を、先に応答の本文として書き出してから、もう一度 AskUserQuestion を呼んでください。"
    "あわせて、質問文には案の要点を入れ、それだけで意味が分かるようにしてください"
    "（質問のフォームを開いている間は、前の本文が隠れることがあるため）。"
)


def find_reference(tool_input):
    """質問文と見出しから、本文を指す言い回しを探して返す。見つからなければ None。"""
    for question in tool_input.get("questions") or []:
        if not isinstance(question, dict):
            continue
        for key in ("question", "header"):
            match = REFERENCE_PATTERN.search(str(question.get(key) or ""))
            if match:
                return match.group(0)
    return None


def load_records(transcript_path):
    """記録ファイル（jsonl）を読み、各行の JSON を返す。読めない行は飛ばす。"""
    records = []
    with open(transcript_path, encoding="utf-8", errors="ignore") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def is_user_input(record, ask_tool_ids):
    """ユーザーが入力した記録か（チャットの入力、または AskUserQuestion への回答）を判定する。"""
    if record.get("type") != "user" or record.get("isMeta"):
        return False
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    if not isinstance(content, list):
        return False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            return True
        if block.get("type") == "tool_result" and block.get("tool_use_id") in ask_tool_ids:
            return True
    return False


def visible_text_length_since_last_input(records):
    """ユーザーが最後に入力してから、本文として出力した文章の文字数を返す。"""
    ask_tool_ids = set()
    length = 0
    for record in records:
        if is_user_input(record, ask_tool_ids):
            length = 0
            continue
        if record.get("type") != "assistant":
            continue
        content = (record.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                length += len((block.get("text") or "").strip())
            elif block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
                ask_tool_ids.add(block.get("id"))
    return length


def main():
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    phrase = find_reference(payload.get("tool_input") or {})
    if phrase is None:
        return 0

    transcript_path = payload.get("transcript_path")
    if not transcript_path:
        return 0
    try:
        records = load_records(transcript_path)
    except OSError:
        return 0

    length = visible_text_length_since_last_input(records)
    if length >= MIN_VISIBLE_TEXT_LENGTH:
        return 0

    print(BLOCK_MESSAGE.format(phrase=phrase, length=length), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
