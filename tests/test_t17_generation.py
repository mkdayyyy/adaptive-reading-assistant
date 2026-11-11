import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pydantic import ValidationError

from rag_generation import GenerationConfig, RAGGenerator, SourceCatalog
from rag_generation.models import ModelAnswer


class GenerationFormatTests(unittest.TestCase):
    def validate(self, text, level):
        return ModelAnswer.model_validate(
            {"status": "answered", "answer": text, "citations": [{"source_id": "source", "quote": "quote"}]},
            context={"level": level},
        )

    def test_m2_example_label_and_sentence_limits(self):
        prose = "Đầu vào có 2.5 đơn vị. Hệ thống nhận tín hiệu. Hệ thống xử lý tín hiệu."
        for label in ("Ví dụ giả định:", "Ví dụ trong tài liệu:"):
            self.validate(f"{prose} {label} Mắt nhận ánh sáng.", "M2")
        for text in (
            "Có một tín hiệu. Ví dụ giả định: Mắt nhận ánh sáng.",
            f"{prose} Mắt nhận ánh sáng.",
            f"{prose} Ví dụ: Mắt nhận ánh sáng.",
            f"{prose} Ví dụ giả định: Mắt nhận ánh sáng. Chẳng hạn mắt thấy màu đỏ.",
            f"{prose} Ví dụ giả định: Mắt nhận ánh sáng. Câu năm. Câu sáu. Câu bảy.",
        ):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                self.validate(text, "M2")

    def test_m3_numbering_and_step_limits(self):
        steps = ["1. Tiếp nhận.", "2. Xử lý.", "3. Diễn giải.", "4. Đối chiếu.", "5. Kiểm tra."]
        for count in (3, 4, 5):
            self.validate("\n".join(steps[:count]), "M3")
        for invalid in (
            steps[:2],
            [*steps, "6. Kết thúc."],
            [steps[0], steps[2], steps[3]],
            ["Các bước", *steps[:3]],
            [steps[0], steps[1], "3."],
            [steps[0], steps[1], "", steps[2]],
        ):
            with self.subTest(steps=invalid), self.assertRaises(ValidationError):
                self.validate("\n".join(invalid), "M3")

    def test_empty_context_refuses_at_every_level_without_gemini(self):
        with TemporaryDirectory() as tmp:
            generator = RAGGenerator(GenerationConfig(model="offline"), SourceCatalog([]),
                                     audit_root=tmp, client=object())
            for level in ("M1", "M2", "M3"):
                result = generator.generate("Tài liệu giải thích điều gì?", [], level=level)
                self.assertEqual((result.level, result.status, result.citations), (level, "insufficient_evidence", []))
                summary = json.loads((Path(tmp) / result.generation_id / "summary.json").read_text())
                self.assertEqual((summary["reason"], summary["network_calls"]), ("empty_context", 0))
