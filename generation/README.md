# T13 — Sinh câu trả lời M1 có nguồn

Module Python nhận câu hỏi và kết quả truy xuất T09, gọi Gemini rồi kiểm tra cấu trúc, ID và quote. File, trang và tọa độ lấy từ catalog nguồn, không lấy từ model. Module bàn giao độc lập để T16 gọi qua adapter.

## Chuẩn bị

Yêu cầu Python 3.10 trở lên. Chạy các lệnh dưới đây từ gốc repository:

```powershell
python -m pip install -e ./generation -e ./retrieval
```

Khôi phục `retrieval/data/`, `retrieval/index/` và `retrieval/evaluation/` từ gói T09.b theo README của retrieval. Đặt `GEMINI_API_KEY` qua môi trường hoặc dùng file `.env` theo `generation/.env.example`. Không đưa key vào code hoặc logs. Model và giới hạn request nằm trong `generation/config/m1.json`; `GEMINI_GENERATION_MODEL` của các script cũ không ghi đè file cấu hình này.

## Callable

```python
import json
from pathlib import Path

from rag_retrieval import GeminiEmbedder, open_retriever
from rag_generation import (
    GenerationConfig, RAGGenerator, SourceCatalog, load_env,
)

load_env("generation/.env")
retriever = open_retriever(
    "retrieval/index/hci-dsa-v1",
    GeminiEmbedder(audit_dir="generation/runtime/embedding", max_retries=0),
)
config = GenerationConfig.model_validate_json(
    Path("generation/config/m1.json").read_text(encoding="utf-8")
)
generator = RAGGenerator(
    config, SourceCatalog.from_retriever(retriever),
    audit_root="generation/runtime/raw",
)

question = "Selection sort tìm và đổi chỗ phần tử nào ở mỗi vòng?"
hits = retriever.retrieve(question, document_id="dsa-elementary-sorts", top_k=5)
result = generator.generate(question, hits, document_id="dsa-elementary-sorts")
response = result.model_dump()
```

Khởi tạo retriever/catalog/generator một lần. Hàm đồng bộ; FastAPI bất đồng bộ cần gọi trong worker/thread pool. `document_id=None` cho phép context từ cả collection. Với luồng đang đọc một PDF, truyền document ID để giới hạn nguồn.

Chọn đoạn: truyền `selected_source_id` và `selected_text` cùng `document_id` vào `generate`. ID phải có trong catalog và đúng tài liệu. Text đang chọn phải nằm trong nguồn đó; kiểm tra selection cho phép gộp khoảng trắng/xuống dòng của PDF. Nguồn được chọn được thêm vào context với ID riêng. Nếu selection đi qua nhiều source, phía T16 cần tách/ánh xạ trước; callable này nhận một source đang chọn.

## Chạy một câu hỏi thật

```powershell
python -m rag_generation --index retrieval/index/hci-dsa-v1 --config generation/config/m1.json --env-file generation/.env --document-id dsa-elementary-sorts --question "Selection sort tìm và đổi chỗ phần tử nào ở mỗi vòng?" --audit-dir generation/runtime/query-01 --out generation/runtime/query-01.json
```

`--out` phải là file mới. Truy vấn mới gọi embedding và generation thật. Thư mục audit lưu riêng phần embedding và generation.

## Kiểm tra đầu ra

- `answered`: M1 có 2–3 câu văn và ít nhất một citation.
- `insufficient_evidence`: nêu giới hạn/đề nghị bổ sung nguồn, citations rỗng. Không ép đủ số câu. Context rỗng được trả trực tiếp, không gọi model.
- Pydantic dùng strict mode, từ chối trường thừa. JSON có key trùng hoặc giá trị NaN/Infinity bị từ chối.
- ID phải thuộc context đã gửi. Nguồn trong context phải khớp catalog về text và metadata. Quote phải là đoạn con nguyên văn, phân biệt hoa thường, không tự sửa quote cho khớp.
- `quote_start`/`quote_end` là chỉ số ký tự Python, tính trên text nguồn, end không bao gồm ký tự cuối. Bbox/bounding_boxes mô tả source, chưa phải tọa độ riêng của từng quote.
- Quy tắc đếm câu dùng dấu `.`, `?`, `!`; không đếm dấu chấm giữa hai chữ số. Prompt yêu cầu tránh viết tắt có dấu chấm. Đây không phải bộ phân tích câu ngôn ngữ tự nhiên.
- Kiểm tra ID/quote không tự chứng minh nội dung trả lời đúng. Cần xem phần rà nội dung riêng trong gói bàn giao.

Output không hợp lệ được gửi sửa tối đa một lần, với cùng context. Nếu vẫn sai, callable ném `GenerationError(code="INVALID_MODEL_OUTPUT")`, lưu `error.json` và không tạo `result.json`. Lỗi API, timeout, safety block hoặc response chưa hoàn thành được báo lỗi riêng và không dùng lượt repair để thử lại. Client không tự retry HTTP.

## Logs

Mỗi lượt có generation ID và thư mục riêng: input/context, prompt/config/schema/hash code, request không credential, raw response, lỗi validation, result hoặc error, và số lượt gọi. Lượt repair giữ cả output lỗi trước đó. Logs không bị ghi đè. Nếu provider echo key, client thay bằng `[REDACTED]`.

`min_interval_seconds` chỉ giãn nhịp trong một client, không quản lý quota chung giữa nhiều tiến trình. Không có fallback model tự động; muốn đổi model phải đổi config và tạo đợt chạy mới.

## Kiểm thử và chạy dev

```powershell
python -m unittest discover -s generation/tests -v
python generation/scripts/evaluate_dev.py prepare --dev-file ../t03-bao/data/dev.json --t09-cases retrieval/evaluation/t09b-dev-v1/cases --index retrieval/index/hci-dsa-v1 --out generation/evaluation/dev-new
python generation/scripts/evaluate_dev.py run --index retrieval/index/hci-dsa-v1 --out generation/evaluation/dev-new --env-file generation/.env
python generation/scripts/verify_run.py --run generation/evaluation/dev-new --index retrieval/index/hci-dsa-v1 --out generation/evaluation/dev-new/verification.json
```

Plan chốt trước khi chạy, có hash code/prompt/config và catalog. 16 câu dùng lại context truy xuất thật đã lưu của T09.b; 4 câu thiếu căn cứ và một câu hỏi thêm truy xuất mới. Gold labels/reference answers chỉ nằm trong file chấm tại máy, không gửi tới Gemini. Holdout không được đọc.

Kiểm thử offline dùng response giả để kiểm tra giới hạn repair/lỗi, không tính là response generation thật. Script verify phát lại validation trên raw responses đã lưu, không gọi mạng.

## Bàn giao cho T16

T13 trả GenerationResult theo schema t13.generation.v1. T16 nhận wheel của module, khởi tạo catalog từ T09 và gọi generate. Phần API chuyển source_id thành id cho frontend; file, trang, quote và offsets giữ từ result đã xác minh.

Source T13 không sửa backend, endpoint hoặc frontend. API contract, query IDs, storage và xử lý HTTP thuộc T16. Đối chiếu giao diện bằng schemas/generation-input.json và schemas/generation-result.json.

Wheel bàn giao có prompt trong package, chỉ cần Pydantic và biến GEMINI_API_KEY. Cấu hình model được truyền bằng GenerationConfig; T16 giữ cấu hình deployment riêng.
