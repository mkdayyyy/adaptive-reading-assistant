"""Reference evidence mapping and scoring; never used by the query embedder."""

import re
import unicodedata


def tokens(text):
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold(), flags=re.UNICODE)


def map_question(question, chunks):
    """Map each quote to exact ordered token spans on its reference PDF page."""
    requirements = []
    for reference in question["reference_sources"]:
        page = [c for c in chunks if (c["document_id"], c["page_number"]) == (reference["document_id"], reference["page_number"])]
        stream, owners = [], []
        for chunk in page:
            words = tokens(chunk["text"])
            stream.extend(words)
            owners.extend([chunk["source_id"]] * len(words))
        for quote in reference["quotes"]:
            needle = tokens(quote)
            groups = []
            if needle:
                for i in range(len(stream) - len(needle) + 1):
                    if stream[i:i + len(needle)] == needle:
                        group = list(dict.fromkeys(owners[i:i + len(needle)]))
                        if group not in groups:
                            groups.append(group)
            requirements.append({"reference_source_id": reference["source_id"], "document_id": reference["document_id"],
                                 "page_number": reference["page_number"], "quote": quote, "source_groups": groups})
    by_id = {c["source_id"]: c for c in chunks}
    relevant = sorted({sid for requirement in requirements for group in requirement["source_groups"] for sid in group
                       if by_id[sid]["retrieval_eligible"]})
    return {"case_id": question["id"], "subject": question["subject"], "document_id": question["document_id"],
            "question": question["question"], "requirements": requirements, "relevant_independent_source_ids": relevant,
            "all_quotes_mapped": bool(requirements) and all(r["source_groups"] for r in requirements)}


def score_results(gold, results):
    """Hit counts an independent relevant chunk; coverage requires every quote span."""
    independent = {r["source_id"] for r in results}
    available = independent | {c["source_id"] for r in results for c in r["context_sources"]}
    checks = [{**requirement, "covered": any(set(group) <= available for group in requirement["source_groups"]),
               "covered_independently": any(set(group) <= independent for group in requirement["source_groups"])}
              for requirement in gold["requirements"]]
    hit_ranks = [r["rank"] for r in results if r["source_id"] in gold["relevant_independent_source_ids"]]
    return {"hit_at_5": bool(hit_ranks), "first_relevant_rank": min(hit_ranks) if hit_ranks else None,
            "all_evidence_at_5": bool(checks) and all(c["covered"] for c in checks),
            "all_evidence_independent_at_5": bool(checks) and all(c["covered_independently"] for c in checks),
            "covered_quotes": sum(c["covered"] for c in checks), "total_quotes": len(checks), "quote_checks": checks}
