"""Run fixed HTTP cases against a local server, saving requests and responses."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.contracts import validate


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3016")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    results = []
    with httpx.Client(base_url=args.base_url, timeout=180) as client:
        health = client.get("/api/v1/health")
        assert health.json()["mode"] == "rag"
        hci = client.get("/api/v1/documents/hci-the-human/sources").json()
        dsa = client.get("/api/v1/documents/dsa-elementary-sorts/sources").json()
        selected = next(s for s in dsa["sources"] if s["page_number"] == 9 and "Repeatedly exchange" in s["text"])
        cases = [
            ("hci", {"document_id": "hci-the-human", "question": "Theo slide, tri giác thị giác gồm hai giai đoạn nào?", "level": "M1"}, 201, "answered"),
            ("dsa-selected", {"document_id": "dsa-elementary-sorts", "question": "Insertion sort xử lý phần tử x thế nào?", "level": "M1", "source_id": selected["id"], "selected_text": selected["text"]}, 201, "answered"),
            ("collection-cross-file", {"document_id": "dsa-elementary-sorts", "scope": "collection", "question": "Theo tài liệu The Human, tri giác thị giác gồm hai giai đoạn nào?", "level": "M1"}, 201, "answered"),
            ("insufficient", {"document_id": "hci-the-human", "question": "Chỉ dựa vào tài liệu này, hãy đưa kiến trúc và siêu tham số huấn luyện mạng neural phân loại cảm xúc từ EEG.", "level": "M1"}, 201, "insufficient_evidence"),
            ("wrong-source", {"document_id": "hci-the-human", "source_id": selected["id"], "question": "Giải thích đoạn này.", "level": "M1"}, 400, None),
            ("hci-m2", {"document_id": "hci-the-human", "question": "Theo slide, tri giác thị giác gồm hai giai đoạn nào?", "level": "M2"}, 201, "answered"),
            ("hci-m3", {"document_id": "hci-the-human", "question": "Theo slide, tri giác thị giác gồm hai giai đoạn nào?", "level": "M3"}, 201, "answered"),
        ]
        save(out / "plan.json", {"cases": [{"id": c[0], "request": c[1], "expected_http": c[2], "expected_status": c[3]} for c in cases],
                                  "upload_file": "data/hci-reading-sample.pdf", "includes_real_model_calls": True})
        for cid, payload, expected_http, expected_status in cases:
            response = client.post("/api/v1/questions", json=payload)
            body = response.json()
            save(out / f"{cid}.json", {"request": payload, "http_status": response.status_code, "response": body})
            assert response.status_code == expected_http, (cid, response.status_code, body)
            if expected_status:
                validate("QuestionResponse", body)
                assert body["level"] == payload["level"]
                assert body["status"] == expected_status, (cid, body["status"])
                if cid == "collection-cross-file":
                    assert body["citations"] and all(c["document_id"] == "hci-the-human" for c in body["citations"])
                if cid == "dsa-selected":
                    assert any(c["page_number"] == 9 and c["original_page_number"] == 27 for c in body["citations"])
                for source in body["citations"]:
                    assert source["quote"] in source["text"]
                    pdf = client.get(source["pdf_url"])
                    assert pdf.content.startswith(b"%PDF")
            else:
                validate("ErrorResponse", body)
            results.append({"case_id": cid, "passed": True, "http_status": response.status_code, "query_id": body.get("id")})
            print(cid, response.status_code, body.get("status", body.get("error", {}).get("code")), flush=True)
        content = (Path(__file__).resolve().parents[1] / "data/hci-reading-sample.pdf").read_bytes()
        upload = client.post("/api/v1/documents/upload", files={"file": ("notes.pdf", content, "application/pdf")}, data={"subject": "HCI"})
        save(out / "upload.json", {"file_sha256": hashlib.sha256(content).hexdigest(), "http_status": upload.status_code, "response": upload.json()})
        assert upload.status_code in (200, 201), upload.text
        doc_id = upload.json()["document_id"]
        metadata = client.get(f"/api/v1/documents/{doc_id}/sources").json()
        assert metadata["sources"]
        payload = {"document_id": doc_id, "question": "Theo tài liệu, hệ thống nên làm gì khi tài liệu đang được tải?", "level": "M1"}
        response = client.post("/api/v1/questions", json=payload)
        save(out / "uploaded-question.json", {"request": payload, "http_status": response.status_code, "response": response.json()})
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "answered"
        validate("QuestionResponse", response.json())
        results.append({"case_id": "upload-process-index-question", "passed": True, "document_id": doc_id, "query_id": response.json()["id"]})
        save(out / "summary.json", {"passed": len(results), "total": len(results), "results": results,
                                     "note": "HTTP and source checks; content review remains separate."})
        print("completed", len(results), flush=True)


if __name__ == "__main__":
    main()
