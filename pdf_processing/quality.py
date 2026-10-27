"""Conservative chunk-use hints, without deleting or inventing PDF content.

These hints are not answer correctness labels. A future retriever should not use
context_only chunks as standalone evidence; all remain addressable for display.
"""
import re


def annotate_quality(chunks):
    for chunk in chunks:
        text = chunk["text"]
        lines = text.splitlines()
        words = re.findall(r"\w+", text, flags=re.UNICODE)
        short_lines = sum(len(re.findall(r"\w+", line)) <= 3 for line in lines)
        kind, warnings = "prose", []
        if re.search(r"\bquiz\b", chunk["section"], re.I) or sum(bool(re.match(r"^[A-D][.)]\s", line)) for line in lines) >= 2:
            kind = "exercise"
            warnings.append("Exercise/question/choices are not an answer key.")
        elif any(re.fullmatch(r"\s*\d+(?:\s+\d+)*\s*", line) for line in lines) and re.search(r"[∼≈²]|\bn\d\b", text):
            kind = "formula_layout"
            warnings.append("Fraction/exponent positions need the PDF layout; do not interpret flattened text as a certified formula.")
        elif len(re.findall(r"\b\w+\s*:", text)) >= 2 and not re.search(r"\b(class|public|private|def|return)\b", text):
            kind = "structured_layout"
            warnings.append("Attribute/slot layout: preserve the page context; do not infer relationships from plain line order.")
        elif "lecture notes" in text.casefold() or re.search(r"https?://|@|\b(?:copyright|faculty of|university)\b", text, re.I):
            kind = "bibliographic"
            warnings.append("Title/credits or contact metadata, not course explanation.")
        elif len(words) <= 3 or (len(lines) >= 2 and short_lines / len(lines) >= .7 and not re.search(r"\bIF\b.*\bTHEN\b", text, re.S)):
            kind = "label_fragment"
            warnings.append("Short labels/diagram fragments require surrounding evidence.")
        elif re.fullmatch(r"(?:LTM:\s*)?example of .+", text, re.I):
            kind = "label_fragment"
            warnings.append("Figure heading only; the figure contents were not extracted.")
        elif len(text) < 80 and not re.search(
                r"\b(is|are|has|have|can|will|should|must|do|does|was|were|be|been|being|"
                r"comprise|represents|stores|means|allows|describes|depends|dependent|apply|applies|"
                r"governed|sort|find|swap|let|repeatedly|exchange|shift|use|if|then|perceive|judge|judges|"
                r"occur|occurs|compensates|controls|respond|happen)\b", text, re.I):
            kind = "label_fragment"
            warnings.append("Brief fragment without a clear proposition; retain only as page context.")
        if re.search(r"\b(public class|private static|def \w+\()", text):
            warnings.append("Code text only; not executed or semantically verified.")
        if re.search(r"(?:\b[A-Z]\s+){7,}[A-Z]\b", text):
            warnings.append("Contains diagram/array labels; do not infer graphical relationships from line order.")
        chunk["content_type"] = kind
        chunk["retrieval_eligible"] = kind == "prose"
        chunk["quality_warnings"] = warnings
    for chunk in chunks:
        chunk["page_context_source_ids"] = [
            other["source_id"] for other in chunks
            if other["source_id"] != chunk["source_id"]
            and other["document_id"] == chunk["document_id"]
            and other["page_number"] == chunk["page_number"]
            and other["section"] == chunk["section"]
            and other["retrieval_eligible"]
        ]
