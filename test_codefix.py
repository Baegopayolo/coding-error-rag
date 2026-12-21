"""python -m unittest -v 로 확인한다. 실제 FactChat API는 호출하지 않는다."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from answer import FactChatError, UNKNOWN, generate, messages, provenance
from prepare import DEST, NOTES, prepare
from search import KeywordIndex, VectorIndex, signature


class TestCodeFix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = prepare()

    def test_sources(self):
        records = [json.loads(s) for s in DEST.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(records, self.rows)
        self.assertEqual(len({r["id"] for r in records}), len(records))
        for r in records:
            meta = r["metadata"]
            lines = (NOTES / meta["source_file"]).read_text(encoding="utf-8-sig").splitlines()
            i = meta["원문시작행"] - 1
            self.assertEqual(lines[i], f"## {r['id']} {meta['조제목']}")
            self.assertEqual(lines[i + 1:i + 5], r["page_content"].splitlines())
            self.assertEqual(meta["조번호"], r["id"])

    def test_reject_duplicate_or_missing_fields(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            dest = folder / "rows.jsonl"
            path = folder / "example.md"
            original = (NOTES / "01_data.md").read_text(encoding="utf-8")
            path.write_text(original, encoding="utf-8")
            prepare(folder, dest)
            snapshot = dest.read_bytes()
            for invalid in [original.replace("## A02", "## A01"),
                            "\n".join(s for s in original.splitlines() if not s.startswith("확인 |"))]:
                path.write_text(invalid, encoding="utf-8")
                with self.assertRaises(ValueError):
                    prepare(folder, dest)
                self.assertEqual(dest.read_bytes(), snapshot)

    def test_prompt(self):
        docs = self.rows[-2:]
        context = messages("테스트 질문", docs)[1]["content"]
        self.assertIn("테스트 질문", context)
        for i, doc in enumerate(docs, 1):
            self.assertIn(f"[문서 {i}] {doc['id']}", context)
            self.assertIn(provenance(doc), context)
            self.assertIn(doc["page_content"], context)
        self.assertNotIn(self.rows[0]["page_content"], context)

    @patch("answer.requests.post")
    def test_generation_guards(self, post):
        with self.assertRaises(FactChatError):
            generate("질문", self.rows[:1], "")
        post.assert_not_called()
        response = post.return_value
        response.status_code = 200
        for reply in [UNKNOWN, "연습 문장 [문서 1]", "번호 없음", "[문서 2]"]:
            response.json.return_value = {"choices": [{"message": {"content": reply}}]}
            if reply in (UNKNOWN, "연습 문장 [문서 1]"):
                self.assertEqual(generate("질문", self.rows[:1], "dummy"), reply)
            else:
                with self.assertRaises(FactChatError):
                    generate("질문", self.rows[:1], "dummy")
        response.status_code = 401
        with self.assertRaisesRegex(FactChatError, "401"):
            generate("질문", self.rows[:1], "dummy")

    def test_fallback(self):
        matches = KeywordIndex(self.rows).search("ModuleNotFoundError", 1)
        self.assertEqual(matches[0]["id"], "C02")
        self.assertIsNone(matches[0]["distance"])

    def test_real_chroma(self):
        idx = VectorIndex(self.rows)
        self.assertEqual(idx.count, len(self.rows))
        self.assertEqual(idx.collection.configuration["hnsw"]["space"], "cosine")
        found = idx.search("git status 실행 위치가 잘못되어 not a git repository 가 나와요")
        self.assertEqual(len(found), 3)
        self.assertIn("W01", [r["id"] for r in found])
        self.assertTrue(VectorIndex(self.rows).reused)
        self.assertGreater(len(found[0]["page_content"]), 0)

    def test_reindex_same_count(self):
        # 분리한 시험용 컬렉션에서 본문 변경, 출처 변경, 삭제를 각각 검증한다.
        subset = deepcopy(self.rows[:2])
        before = VectorIndex(subset)
        subset[0]["page_content"] += " 변경 점검용 문구"
        after = VectorIndex(subset)
        self.assertNotEqual(before.collection.name, after.collection.name)
        stored = after.collection.get(ids=[subset[0]["id"]], include=["documents"])
        self.assertEqual(stored["documents"][0], subset[0]["page_content"])
        old = signature(subset)
        subset[0]["metadata"]["원문시작행"] += 1
        self.assertNotEqual(old, signature(subset))
        self.assertEqual(VectorIndex(subset[:1]).count, 1)
        self.assertEqual(VectorIndex(self.rows).count, len(self.rows))


if __name__ == "__main__":
    unittest.main()
